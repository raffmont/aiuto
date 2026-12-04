# Runtime license inventory

| Component | License and provenance |
| --- | --- |
| llama.cpp 08dc1cea9e96f2f6fab5ba0dcb29d5f2b802090d | MIT, [release and source](https://github.com/ggml-org/llama.cpp/tree/08dc1cea9e96f2f6fab5ba0dcb29d5f2b802090d) |
| Qwen3-8B Q4_K_M | Apache-2.0, [official GGUF repository](https://huggingface.co/Qwen/Qwen3-8B-GGUF) |
| Whisper large-v3-turbo CTranslate2 weights | MIT, [published conversion](https://huggingface.co/dropbox-dash/faster-whisper-large-v3-turbo) |
| Faster-Whisper and CTranslate2 | MIT, [Faster-Whisper source](https://github.com/SYSTRAN/faster-whisper), [CTranslate2 source](https://github.com/OpenNMT/CTranslate2) |
| Kokoro weights and voices | Apache-2.0, [original model](https://huggingface.co/hexgrad/Kokoro-82M), [ONNX conversion release](https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.0) |
| kokoro-onnx and ONNX Runtime (`onnxruntime` and `onnxruntime-gpu` 1.26.0) | MIT, [kokoro-onnx source](https://github.com/thewh1teagle/kokoro-onnx), [ONNX Runtime source](https://github.com/microsoft/onnxruntime) |
| Stable Diffusion XL base 1.0 (revision 462165984030d82259a11f4367a4eed129e94a7b) | CreativeML Open RAIL++-M, [model card and license](https://huggingface.co/stabilityai/stable-diffusion-xl-base-1.0). The license's use restrictions (Attachment A) apply to the deployment and to generated images, and must be passed on if the model is redistributed |
| SDXL VAE fp16 fix (revision 207b116dae70ace3637169f1ddd2434b91b3a8cd) | MIT, [madebyollin/sdxl-vae-fp16-fix](https://huggingface.co/madebyollin/sdxl-vae-fp16-fix) |
| YuNet face detector 2023mar (revision 3cc26e7f1014a5ee5d74a42acee58bafc9d0a310) | MIT, [OpenCV model repository](https://huggingface.co/opencv/face_detection_yunet) |
| OpenVoice V2 tone colour converter checkpoint (revision f36e7edfe1684461a8343844af60babc2efbb727) | MIT, [myshell-ai/OpenVoiceV2](https://huggingface.co/myshell-ai/OpenVoiceV2) |
| OpenVoice converter network code in `backend/openvoice/` (commit 74a1d147b17a8c3092dd5430504bd83ef6c7eb23) | MIT, Copyright 2024 MyShell.ai, [upstream](https://github.com/myshell-ai/OpenVoice); the licence text is in `backend/openvoice/LICENSE` |
| PyTorch 2.15, diffusers 0.43, transformers 5.25, accelerate, safetensors | BSD-3-Clause (PyTorch) and Apache-2.0, per upstream distribution metadata; pinned in `avatar/requirements.lock` |
| OpenCV (opencv-python-headless 5.1) and Pillow | Apache-2.0 and MIT-CMU (HPND), respectively |
| Pipecat 1.17.0 (pipecat-ai) | BSD-2-Clause, [upstream](https://github.com/pipecat-ai/pipecat); pinned in `backend/requirements.lock` with its dependencies (aiohttp, loguru, openai and others, MIT, Apache-2.0 or BSD per distribution metadata) |
| Silero VAD model (`silero_vad.onnx`, bundled in pipecat-ai 1.17.0) | MIT, [snakers4/silero-vad](https://github.com/snakers4/silero-vad) |
| aiortc 1.14, aioice and pylibsrtp (with libsrtp) | BSD-3-Clause, [aiortc](https://github.com/aiortc/aiortc), [libsrtp](https://github.com/cisco/libsrtp) |
| coturn 4.10.0 (`coturn/coturn:4.10.0-alpine`, pinned by digest) | BSD-3-Clause, [upstream](https://github.com/coturn/coturn) |
| espeak-ng | GPL-3.0-or-later, [upstream](https://github.com/espeak-ng/espeak-ng) |
| libsndfile | LGPL-2.1-or-later, [upstream](https://github.com/libsndfile/libsndfile) |
| FastAPI, Uvicorn, Pydantic, React, Vite | MIT or BSD-3-Clause per upstream distribution metadata |
| PyJWT and cryptography | MIT and Apache-2.0 OR BSD-3-Clause, respectively |
| Three.js | MIT, [upstream](https://github.com/mrdoob/three.js) |
| PostgreSQL and psycopg | PostgreSQL License and LGPL-3.0-or-later, respectively |
| NVIDIA driver, CUDA, and cuDNN (in the app image: cuBLAS, cuDNN, CUDA runtime, NVRTC, cuFFT and cuRAND 12.8 wheels; also the CUDA 13 wheels in the avatar image) | Proprietary NVIDIA runtime exception |

The model download script pins revisions and verifies checksums. The Python and npm manifests identify the packaged dependencies. The interface uses original CSS and system fonts and does not download assets. Record an explicit license when releasing project source. Imported teaching materials retain their own licenses.
