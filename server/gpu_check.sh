#!/bin/sh
# The ollama container sometimes loses the GPU ("Failed to initialize NVML: Unknown Error", after the host reloads its
# services); the model then runs on the CPU only and the LLM review takes hours instead of minutes. Restarting the
# container brings the GPU back. Run hourly and before each LLM review (crontab, see llm_cron.sh).
if docker exec ollama nvidia-smi -L >/dev/null 2>&1; then exit 0; fi
echo "ollama lost the GPU; restarting the container"
docker restart ollama >/dev/null
sleep 5
if docker exec ollama nvidia-smi -L >/dev/null 2>&1; then echo "ollama: GPU back"; else echo "ollama: GPU still missing after a restart" >&2; exit 1; fi
