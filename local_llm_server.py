"""Free local LLM server for Bombifind's Alpha assistant.

Runs Qwen2.5-1.5B-Instruct (Apache 2.0) locally on this machine using
PyTorch + Hugging Face Transformers. Exposes an OpenAI-compatible endpoint:

    POST /v1/chat/completions
    GET  /health

Start with:
    python local_llm_server.py --port 8766

No API key, no cloud, no cost. Model is downloaded once into the Hugging Face
cache (~3 GB). Falls back to CPU automatically if no CUDA GPU is present.
"""

import argparse
import os
import time

import torch
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from transformers import AutoModelForCausalLM, AutoTokenizer

DEFAULT_MODEL = "Qwen/Qwen2.5-1.5B-Instruct"

app = FastAPI(title="Bombifind Local LLM", description="Free local chat model for Alpha")
tokenizer = None
model = None
device = None
model_id = DEFAULT_MODEL


def load(model_name: str = DEFAULT_MODEL):
    global tokenizer, model, device, model_id
    model_id = model_name
    device = "cuda" if torch.cuda.is_available() else "cpu"
    dtype = torch.float32  # fp16 can produce NaN logits on some drivers; fp32 is stable on 8 GB VRAM
    print(f"Loading {model_name} on {device} ({dtype})...", flush=True)
    tokenizer = AutoTokenizer.from_pretrained(model_name)
    model = AutoModelForCausalLM.from_pretrained(
        model_name,
        torch_dtype=dtype,
        device_map="auto" if device == "cuda" else None,
    )
    model.eval()
    if device == "cpu":
        model.to(device)
    print("Model ready.", flush=True)


@app.on_event("startup")
def startup():
    load(os.environ.get("BOMBIFIND_LOCAL_MODEL", DEFAULT_MODEL))


@app.get("/health")
def health():
    return {
        "status": "ok" if model is not None else "loading",
        "model": model_id,
        "device": device,
        "free_local": True,
    }


def _to_chat_completion(content: str, req: dict) -> dict:
    return {
        "id": "chatcmpl-bombifind-local",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": req.get("model") or model_id,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
    }


@app.post("/v1/chat/completions")
async def chat_completions(request: Request):
    try:
        req = await request.json()
    except Exception as exc:
        return JSONResponse({"error": f"Invalid JSON: {exc}"}, status_code=400)
    messages = req.get("messages") or []
    if not messages:
        return JSONResponse({"error": "messages required"}, status_code=400)

    prompt = tokenizer.apply_chat_template(
        messages, tokenize=False, add_generation_prompt=True
    )
    inputs = tokenizer(prompt, return_tensors="pt").to(model.device)
    max_new = int(req.get("max_tokens") or 300)
    temperature = float(req.get("temperature") if req.get("temperature") is not None else 0.4)
    with torch.no_grad():
        out = model.generate(
            **inputs,
            max_new_tokens=max_new,
            do_sample=False,  # greedy: deterministic, fast, no NaN sampling
            top_p=1.0,
            pad_token_id=tokenizer.eos_token_id,
        )
    new_tokens = out[0][inputs["input_ids"].shape[-1]:]
    text = tokenizer.decode(new_tokens, skip_special_tokens=True).strip()
    return _to_chat_completion(text, req)


@app.post("/")
async def root_chat(request: Request):
    return await chat_completions(request)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    args = parser.parse_args()
    os.environ["BOMBIFIND_LOCAL_MODEL"] = args.model
    import uvicorn

    uvicorn.run(app, host=args.host, port=args.port)
