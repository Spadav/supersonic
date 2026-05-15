import os
import json
import logging
import re
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, UploadFile, File
from fastapi.responses import Response, HTMLResponse, FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from tts_engine import engine, SUPPORTED_LANGS, CONTENT_TYPES
from voice_map import OPENAI_TO_SUPERTONIC, NATIVE_VOICES, resolve_voice, list_custom_voice_names, CUSTOM_VOICES_DIR

logging.basicConfig(
    level=os.getenv("SUPERSONIC_LOG_LEVEL", "INFO"),
    format="%(asctime)s [%(levelname)s] %(message)s",
)
log = logging.getLogger(__name__)

HOST = os.getenv("SUPERSONIC_HOST", "0.0.0.0")
PORT = int(os.getenv("SUPERSONIC_PORT", 8880))
VOICE_NAME_PATTERN = re.compile(r"[^A-Za-z0-9_.-]+")


def safe_voice_name(name: str) -> str:
    name = Path(name).stem.strip()
    name = VOICE_NAME_PATTERN.sub("_", name)
    return name.strip("._") or "voice"


@asynccontextmanager
async def lifespan(app: FastAPI):
    log.info("Starting SuperSonic on %s:%d ...", HOST, PORT)
    _ = engine.model  # trigger lazy load
    yield
    log.info("Shutting down.")


app = FastAPI(title="SuperSonic", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class SpeechRequest(BaseModel):
    model: str = "tts-1"
    input: str = Field(..., min_length=1, max_length=4096)
    voice: str = "alloy"
    response_format: str = "wav"
    speed: float = Field(default=1.0, ge=0.7, le=2.0)
    # Supertonic-specific extras
    language: str = "en"
    steps: int = Field(default=8, ge=5, le=12)


# --- API Endpoints ---

@app.post("/v1/audio/speech")
async def audio_speech(req: SpeechRequest):
    if not req.input or not req.input.strip():
        raise HTTPException(status_code=400, detail="Input text is empty")

    try:
        voice = resolve_voice(req.voice)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    fmt = req.response_format.lower()
    if fmt not in CONTENT_TYPES:
        raise HTTPException(status_code=400,
                           detail=f"Unsupported format '{fmt}'. Use: {', '.join(CONTENT_TYPES.keys())}")
    if fmt not in ("wav", "pcm") and not engine._ffmpeg_available:
        raise HTTPException(status_code=400,
                           detail=f"ffmpeg not installed. Use 'wav' or 'pcm'.")

    lang = req.language.lower()
    if lang not in [l.lower() for l in SUPPORTED_LANGS] and lang != "na":
        log.warning("Unknown language '%s', using 'na' fallback", lang)
        lang = "na"

    try:
        audio_bytes, duration, gen_time = engine.synthesize(
            text=req.input,
            voice=voice,
            lang=lang,
            speed=req.speed,
            steps=req.steps,
            response_format=fmt,
        )
    except Exception as e:
        log.error("Synthesis failed: %s", e)
        raise HTTPException(status_code=500, detail=str(e))

    rtf = gen_time / duration if duration > 0 else 0

    return Response(
        content=audio_bytes,
        media_type=CONTENT_TYPES.get(fmt, "audio/wav"),
        headers={
            "X-Generation-Time": str(round(gen_time, 4)),
            "X-Audio-Duration": str(round(duration, 4)),
            "X-RTF": str(round(rtf, 4)),
            "X-Model": "supertonic-3",
        },
    )


@app.post("/v1/audio/stream")
async def audio_stream(req: SpeechRequest, chunk_size: int = 300):
    """Stream synthesis as SSE events. Each chunk sent as it's generated."""
    if not req.input or not req.input.strip():
        raise HTTPException(status_code=400, detail="Input text is empty")

    try:
        voice = resolve_voice(req.voice)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    lang = req.language.lower()
    if lang not in [l.lower() for l in SUPPORTED_LANGS] and lang != "na":
        lang = "na"

    def stream_generator():
        try:
            for event in engine.stream_chunks(
                text=req.input,
                voice=voice,
                lang=lang,
                speed=req.speed,
                steps=req.steps,
                max_chunk_length=chunk_size,
            ):
                yield f"data: {event}\n\n"
        except Exception as e:
            log.error("Streaming failed: %s", e)
            yield f"data: {json.dumps({'type': 'error', 'detail': str(e)})}\n\n"

    return StreamingResponse(
        stream_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",  # Disable nginx buffering
        },
    )


@app.get("/v1/audio/voices")
async def list_voices():
    voices = []
    for name, sv in OPENAI_TO_SUPERTONIC.items():
        voices.append({"name": name, "supertonic_voice": sv, "type": "openai_mapped"})
    for name in NATIVE_VOICES:
        voices.append({"name": name, "supertonic_voice": name, "type": "native"})
    for name in list_custom_voice_names():
        json_path = CUSTOM_VOICES_DIR / f"{name}.json"
        meta = {}
        try:
            with open(json_path) as f:
                data = json.load(f)
                if isinstance(data, dict):
                    meta = {
                        "display_name": data.get("display_name", name),
                        "description": data.get("description", ""),
                    }
        except Exception:
            pass
        voices.append({
            "name": name,
            "supertonic_voice": str(json_path),
            "type": "custom",
            **meta,
        })

    languages = [
        {"code": c, "name": n} for c, n in [
            ("en", "English"), ("ko", "Korean"), ("ja", "Japanese"),
            ("ar", "Arabic"), ("bg", "Bulgarian"), ("cs", "Czech"),
            ("da", "Danish"), ("de", "German"), ("el", "Greek"),
            ("es", "Spanish"), ("et", "Estonian"), ("fi", "Finnish"),
            ("fr", "French"), ("hi", "Hindi"), ("hr", "Croatian"),
            ("hu", "Hungarian"), ("id", "Indonesian"), ("it", "Italian"),
            ("lt", "Lithuanian"), ("lv", "Latvian"), ("nl", "Dutch"),
            ("pl", "Polish"), ("pt", "Portuguese"), ("ro", "Romanian"),
            ("ru", "Russian"), ("sk", "Slovak"), ("sl", "Slovenian"),
            ("sv", "Swedish"), ("tr", "Turkish"), ("uk", "Ukrainian"),
            ("vi", "Vietnamese"),
        ]
    ]
    return {"voices": voices, "languages": languages}


@app.post("/v1/audio/voices/upload")
async def upload_voice(file: UploadFile = File(...)):
    """Upload a custom voice style JSON file."""
    if not file.filename.endswith(".json"):
        raise HTTPException(status_code=400, detail="File must be a .json voice style file")

    content = await file.read()
    # Validate JSON
    try:
        data = json.loads(content)
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="Invalid JSON file")

    # Extract voice name from metadata or filename
    name = safe_voice_name(file.filename)
    if isinstance(data, dict):
        data["display_name"] = data.get("display_name", name)
        content = json.dumps(data, indent=2).encode()
        name = safe_voice_name(data.get("display_name", name))

    # Save
    dest = CUSTOM_VOICES_DIR / f"{name}.json"
    dest.write_bytes(content)

    log.info("Custom voice uploaded: %s (%d bytes)", name, len(content))
    return {
        "name": name,
        "type": "custom",
        "path": str(dest),
        "message": f"Voice '{name}' registered. Use it with voice='{name}'.",
    }


@app.delete("/v1/audio/voices/{voice_name}")
async def delete_voice(voice_name: str):
    """Delete a custom voice."""
    if voice_name in OPENAI_TO_SUPERTONIC or voice_name in NATIVE_VOICES:
        raise HTTPException(status_code=400, detail="Cannot delete built-in voices")

    json_path = CUSTOM_VOICES_DIR / f"{voice_name}.json"
    if not json_path.exists():
        raise HTTPException(status_code=404, detail=f"Voice '{voice_name}' not found")

    json_path.unlink()
    # Clear from engine cache
    engine._voice_cache.pop(str(json_path), None)
    return {"message": f"Voice '{voice_name}' deleted"}


@app.get("/v1/models")
async def list_models():
    return {
        "data": [{
            "id": "supertonic-3",
            "object": "model",
            "owned_by": "supertone",
            "created": 1745971200,
        }]
    }


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "model": "supertonic-3",
        "model_loaded": engine._model is not None,
        "voices": len(engine.voice_names) if engine._model else 0,
        "custom_voices": len(list_custom_voice_names()),
        "languages": 31,
        "sample_rate": engine.sample_rate if engine._model else 0,
    }


# --- Static files / WebUI ---

STATIC_DIR = Path(__file__).parent / "static"

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/")
    async def webui():
        index = STATIC_DIR / "index.html"
        if index.exists():
            return FileResponse(str(index))
        return HTMLResponse("<h1>SuperSonic</h1><p>No WebUI yet.</p>")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=HOST, port=PORT)
