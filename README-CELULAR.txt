VIDEOREMAKE AI — PUBLICAÇÃO PELO CELULAR

O ZIP contém o projeto preparado para hospedagem Docker. Não é um APK e não fica instalado no telefone: depois da publicação, você acessa por um link no Chrome.

PASSO 1 — EXTRAIR
Extraia o ZIP no celular usando o gerenciador de arquivos.

PASSO 2 — SUBIR PARA UM REPOSITÓRIO
No navegador, entre em github.com e faça login/crie uma conta.
Crie um repositório chamado videoremake-ai.
Envie os arquivos e pastas extraídos mantendo a estrutura:
- Dockerfile
- render.yaml
- backend/
- frontend/

Dica: se o envio de pastas não aparecer no celular, ative "Versão para computador" no menu do navegador.

PASSO 3 — PUBLICAR
Entre em dashboard.render.com e conecte sua conta GitHub.
Escolha New > Blueprint e selecione o repositório videoremake-ai.
O Render vai ler render.yaml e criar o serviço. Aguarde o build terminar.
Quando aparecer Live, abra o endereço *.onrender.com mostrado no painel.

LIMITES DESTA CONFIGURAÇÃO DE TESTE
- A instância gratuita pode dormir após 15 minutos sem acesso.
- Arquivos enviados podem desaparecer quando o serviço reiniciar.
- O limite de upload foi reduzido para 40 MB.
- A transcrição Whisper fica desligada para reduzir uso de memória.
- A montagem de vídeo pode falhar ou ficar lenta no plano gratuito, pois FFmpeg precisa de CPU e memória.
- Não envie vídeos privados ou sensíveis para uma demonstração pública.
- Para guardar vídeos e processar arquivos maiores, será necessário configurar armazenamento persistente e uma instância com mais recursos.

Para gerar roteiros com OpenAI, configure OPENAI_API_KEY como variável secreta no painel do serviço. Nunca coloque a chave dentro dos arquivos públicos do repositório.
