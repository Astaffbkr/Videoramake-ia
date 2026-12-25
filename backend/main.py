import os, uuid, json, shutil, subprocess
from pathlib import Path
from fastapi import FastAPI, UploadFile, File, Form, HTTPException, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

BASE=Path(os.getenv("DATA_DIR","./data")).resolve()
UPLOADS=BASE/"uploads"; JOBS=BASE/"jobs"; OUTPUTS=BASE/"outputs"
for p in (UPLOADS,JOBS,OUTPUTS): p.mkdir(parents=True,exist_ok=True)
MAX_BYTES=int(os.getenv("MAX_UPLOAD_MB","200"))*1024*1024
ALLOWED={".mp4",".mov",".webm",".m4v",".mp3",".wav",".m4a"}
app=FastAPI(title="VideoRemake AI API",version="0.3.0")
app.add_middleware(CORSMiddleware,allow_origins=os.getenv("CORS_ORIGINS","http://localhost:8080,http://127.0.0.1:8080").split(","),allow_credentials=False,allow_methods=["*"],allow_headers=["*"])
app.mount("/outputs",StaticFiles(directory=str(OUTPUTS)),name="outputs")

def run(cmd):
    p=subprocess.run(cmd,capture_output=True,text=True)
    if p.returncode: raise RuntimeError((p.stderr or "FFmpeg error")[-2500:])
    return p.stdout

def probe(path):
    raw=run(["ffprobe","-v","error","-show_entries","format=duration:stream=codec_type,width,height","-of","json",str(path)])
    data=json.loads(raw); stream=next((s for s in data.get("streams",[]) if s.get("codec_type")=="video"),{})
    return {"duration_seconds":round(float(data.get("format",{}).get("duration",0)),2),"width":stream.get("width"),"height":stream.get("height")}

def transcribe(audio):
    try:
        from faster_whisper import WhisperModel
        model=WhisperModel(os.getenv("WHISPER_MODEL","small"),device="cpu",compute_type="int8")
        segs,info=model.transcribe(str(audio),language="pt",vad_filter=True)
        return {"available":True,"language":info.language,"segments":[{"start":round(s.start,2),"end":round(s.end,2),"text":s.text.strip()} for s in segs]}
    except Exception as e: return {"available":False,"message":str(e),"segments":[]}

def analyze_job(job_id,path,goal,notes):
    d=JOBS/job_id; d.mkdir(exist_ok=True)
    try:
        meta=probe(path); audio=d/"audio.wav"
        run(["ffmpeg","-y","-i",str(path),"-vn","-ac","1","-ar","16000",str(audio)])
        transcript=transcribe(audio)
        frames=d/"frames"; frames.mkdir(exist_ok=True)
        samples=[]
        for i in range(min(12,max(1,int(meta["duration_seconds"]//5)+1))):
            t=min(i*5,max(0,meta["duration_seconds"]-.1)); f=frames/f"frame_{i:02d}.jpg"
            try:
                run(["ffmpeg","-y","-ss",str(t),"-i",str(path),"-frames:v","1","-vf","scale='min(640,iw)':-2",str(f)])
                samples.append({"time":t,"file":f.name})
            except: pass
        ocr=[]
        try:
            import pytesseract
            from PIL import Image
            for x in samples:
                txt=pytesseract.image_to_string(Image.open(frames/x["file"]),lang=os.getenv("TESSERACT_LANG","por+eng")).strip()
                if txt: ocr.append({"time":x["time"],"text":txt})
        except Exception as e: ocr_error=str(e)
        spoken=" ".join(x["text"] for x in transcript.get("segments",[]))
        screen=" ".join(x["text"] for x in ocr)
        prompt=f"""Crie uma proposta ORIGINAL de vídeo vertical em português brasileiro. Use somente tema e intenção geral como referência. Não copie falas, legendas, frases criativas, sequência expressiva ou identidade visual. Sugira cenas novas e textos originais. Responda JSON com title, core_idea, scenes (cada uma com duration_seconds, narration_original, on_screen_text_original, visual_description), closing_cta. Objetivo: {goal}. Observações: {notes}. Contexto falado: {spoken[:7000]}. Texto de tela para contexto, não copiar: {screen[:2500]}"""
        generation={"status":"needs_api_key","prompt_for_model":prompt}
        if os.getenv("OPENAI_API_KEY"):
            try:
                from openai import OpenAI
                c=OpenAI()
                r=c.chat.completions.create(model=os.getenv("OPENAI_MODEL","gpt-4o-mini"),messages=[{"role":"system","content":"Responda apenas JSON válido."},{"role":"user","content":prompt}],response_format={"type":"json_object"})
                generation={"status":"script_ready","script":json.loads(r.choices[0].message.content)}
            except Exception as e: generation={"status":"script_error","message":str(e),"prompt_for_model":prompt}
        result={"job_id":job_id,"status":"analysis_complete","metadata":meta,"transcription":transcript,"screen_text":{"items":ocr,"error":locals().get("ocr_error")},"frames_sampled":samples,"generation":generation}
    except Exception as e: result={"job_id":job_id,"status":"failed","error":str(e)}
    (d/"result.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")

@app.get("/health")
def health(): return {"ok":True,"version":"0.3.0"}

@app.post("/api/jobs")
async def create_job(background_tasks:BackgroundTasks,video:UploadFile=File(...),goal:str=Form("O assunto e a mensagem principal"),notes:str=Form("")):
    ext=Path(video.filename or "").suffix.lower()
    if ext not in {".mp4",".mov",".webm",".m4v"}: raise HTTPException(400,"Envie MP4, MOV ou WebM.")
    job=str(uuid.uuid4()); path=UPLOADS/f"{job}{ext}"; size=0
    with path.open("wb") as out:
        while chunk:=await video.read(1024*1024):
            size+=len(chunk)
            if size>MAX_BYTES: path.unlink(missing_ok=True); raise HTTPException(413,"Arquivo excede o limite.")
            out.write(chunk)
    await video.close(); background_tasks.add_task(analyze_job,job,path,goal,notes)
    return {"job_id":job,"status":"queued"}

@app.get("/api/jobs/{job}")
def get_job(job:str):
    p=JOBS/job/"result.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {"job_id":job,"status":"processing"}

def srt_time(sec):
    ms=int(max(0,sec)*1000); h=ms//3600000; ms%=3600000; m=ms//60000; ms%=60000; s=ms//1000; ms%=1000
    return f"{h:02}:{m:02}:{s:02},{ms:03}"

@app.post("/api/render")
async def render_video(clips:list[UploadFile]=File(...),captions:str=Form(""),voiceover:UploadFile|None=File(None)):
    if not clips: raise HTTPException(400,"Envie ao menos um clipe alternativo.")
    if len(clips)>12: raise HTTPException(400,"Máximo de 12 clipes por montagem.")
    job=uuid.uuid4().hex; d=JOBS/job; d.mkdir(exist_ok=True); clip_paths=[]
    try:
        for i,clip in enumerate(clips):
            ext=Path(clip.filename or "").suffix.lower()
            if ext not in {".mp4",".mov",".webm",".m4v"}: raise HTTPException(400,"Todos os clipes devem ser MP4, MOV ou WebM.")
            dest=d/f"clip_{i:02}{ext}"; size=0
            with dest.open("wb") as out:
                while chunk:=await clip.read(1024*1024):
                    size+=len(chunk)
                    if size>MAX_BYTES: raise HTTPException(413,"Um dos clipes excede o limite.")
                    out.write(chunk)
            clip_paths.append(dest)
        normalized=[]
        for i,p in enumerate(clip_paths):
            out=d/f"norm_{i:02}.mp4"
            # Cada cena é normalizada para 1080x1920, sem usar o vídeo de referência.
            run(["ffmpeg","-y","-i",str(p),"-t","8","-an","-vf","scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps=30,setsar=1","-c:v","libx264","-preset","veryfast","-pix_fmt","yuv420p",str(out)])
            normalized.append(out)
        concat=d/"concat.txt"
        concat.write_text("".join(f"file '{p.as_posix()}'\n" for p in normalized),encoding="utf-8")
        silent=d/"silent.mp4"
        run(["ffmpeg","-y","-f","concat","-safe","0","-i",str(concat),"-c","copy",str(silent)])
        final=OUTPUTS/f"{job}.mp4"
        if captions.strip():
            # Texto de legenda livre, dividido em blocos de 2,5 s; limita tamanho para evitar arquivos excessivos.
            lines=[x.strip() for x in captions.splitlines() if x.strip()][:80]
            srt=d/"captions.srt"; duration=sum(min(8,probe(x)["duration_seconds"]) for x in normalized)
            chunk=max(1.5,duration/max(1,len(lines)))
            entries=[]
            for i,line in enumerate(lines):
                safe=line.replace("-->","→")
                entries.append(f"{i+1}\n{srt_time(i*chunk)} --> {srt_time(min(duration,(i+1)*chunk))}\n{safe}\n")
            srt.write_text("\n".join(entries),encoding="utf-8")
            vf=f"subtitles={srt.as_posix()}:force_style='FontName=Arial,FontSize=22,PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,BorderStyle=1,Outline=2,Alignment=2,MarginV=150'"
            run(["ffmpeg","-y","-i",str(silent),"-vf",vf,"-c:v","libx264","-preset","veryfast","-pix_fmt","yuv420p","-an",str(final)])
        else: shutil.copy2(silent,final)
        if voiceover and voiceover.filename:
            vext=Path(voiceover.filename).suffix.lower()
            if vext not in {".mp3",".wav",".m4a"}: raise HTTPException(400,"Narração deve ser MP3, WAV ou M4A.")
            vp=d/f"voice{vext}"
            with vp.open("wb") as out:
                while chunk:=await voiceover.read(1024*1024): out.write(chunk)
            mixed=OUTPUTS/f"{job}_with_audio.mp4"
            run(["ffmpeg","-y","-i",str(final),"-i",str(vp),"-map","0:v:0","-map","1:a:0","-c:v","copy","-c:a","aac","-shortest",str(mixed)])
            final.unlink(missing_ok=True); final=mixed
        return {"status":"render_complete","job_id":job,"video_url":f"/outputs/{final.name}","metadata":probe(final)}
    except HTTPException: raise
    except Exception as e: raise HTTPException(500,f"Falha ao montar vídeo: {e}")

@app.delete("/api/jobs/{job}")
def delete_job(job:str):
    shutil.rmtree(JOBS/job,ignore_errors=True)
    for p in UPLOADS.glob(f"{job}.*"): p.unlink(missing_ok=True)
    return {"deleted":True}


# A interface web é servida pelo mesmo endereço da API.
app.mount("/", StaticFiles(directory="/app/frontend", html=True), name="frontend")
