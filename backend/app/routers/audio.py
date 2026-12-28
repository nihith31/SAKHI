import base64
import logging
import tempfile
import os

import httpx

from fastapi import APIRouter, UploadFile, File, HTTPException, Depends
from fastapi.responses import JSONResponse

from app.config import settings
from app.services.auth import get_current_user

log = logging.getLogger("sakhi.audio")

# Graceful imports
try:
    import av
    AV_AVAILABLE = True
except ImportError:
    AV_AVAILABLE = False

router = APIRouter(prefix="/api/audio", tags=["audio"])


def convert_to_wav_bytes(audio_bytes: bytes, filename: str) -> bytes:
    """
    Uses PyAV to decode any audio format (m4a, aac, mp4, webm, etc.)
    and re-encodes to a PCM WAV (16 kHz, mono) suitable for SpeechRecognition.
    Falls back to returning raw bytes if PyAV is unavailable or conversion fails.
    """
    if not AV_AVAILABLE:
        return audio_bytes

    tmp_in_path = None
    tmp_out_path = None
    try:
        suffix = os.path.splitext(filename)[1] or ".audio"

        # Write incoming audio bytes to a temp input file
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp_in:
            tmp_in.write(audio_bytes)
            tmp_in_path = tmp_in.name

        # Prepare a temp output path for the WAV
        fd, tmp_out_path = tempfile.mkstemp(suffix=".wav")
        os.close(fd)

        # Transcode to 16 kHz mono PCM WAV using PyAV
        with av.open(tmp_in_path) as in_container:
            audio_stream = next(
                (s for s in in_container.streams if s.type == "audio"), None
            )
            if audio_stream is None:
                raise RuntimeError("No audio stream found in uploaded file.")

            resampler = av.AudioResampler(
                format="s16",
                layout="mono",
                rate=16000,
            )

            out_container = av.open(tmp_out_path, mode="w", format="wav")
            out_stream = out_container.add_stream("pcm_s16le", rate=16000)

            for frame in in_container.decode(audio_stream):
                frame.pts = None
                for resampled in resampler.resample(frame):
                    resampled.pts = None
                    for packet in out_stream.encode(resampled):
                        out_container.mux(packet)

            # Flush encoder
            for packet in out_stream.encode(None):
                out_container.mux(packet)

            out_container.close()

        # Read converted WAV bytes
        with open(tmp_out_path, "rb") as f:
            wav_bytes = f.read()

        return wav_bytes

    except Exception as e:
        # Gracefully fall back to raw bytes; SpeechRecognition will try its best
        log.warning("PyAV conversion failed (%s), falling back to raw bytes.", e)
        return audio_bytes
    finally:
        for path in [tmp_in_path, tmp_out_path]:
            if path and os.path.exists(path):
                try:
                    os.unlink(path)
                except Exception:
                    pass


LANGUAGE_NAMES = {"en": "English", "hi": "Hindi", "te": "Telugu"}


def _transcribe_with_gemini(wav_bytes: bytes, language: str) -> str:
    """Sends audio to Gemini's speech-to-text model and returns the transcript."""
    lang_name = LANGUAGE_NAMES.get((language or "en-IN").split("-")[0].lower(), "English")
    payload = {
        "contents": [{
            "parts": [
                {"text": f"Transcribe this audio exactly as spoken. The speaker is most likely speaking {lang_name}. "
                         f"Write {lang_name} in its native script. Output only the transcript, nothing else."},
                {"inline_data": {"mime_type": "audio/wav", "data": base64.b64encode(wav_bytes).decode()}},
            ]
        }]
    }
    resp = httpx.post(
        f"{settings.GEMINI_NATIVE_URL}/models/{settings.STT_MODEL}:generateContent",
        headers={"x-goog-api-key": settings.GEMINI_API_KEY},
        json=payload,
        timeout=60,
    )
    resp.raise_for_status()
    parts = resp.json()["candidates"][0]["content"]["parts"]
    return " ".join(p.get("text", "") for p in parts).strip()


@router.post("/transcribe")
async def transcribe_audio(
    file: UploadFile = File(...),
    language: str = "en-IN",
    current_user=Depends(get_current_user),
):
    """
    Accepts an audio file (any format supported by PyAV: m4a, aac, mp4, wav, webm, etc.)
    and returns its transcription using Gemini speech-to-text.

    Query params:
      - language: BCP-47 language tag hint (default: en-IN).
                  Supported: en-IN, hi-IN, te-IN
    """
    if not settings.GEMINI_API_KEY:
        raise HTTPException(status_code=503, detail="Voice input is not configured on the server.")

    try:
        audio_bytes = await file.read()
        filename = file.filename or "recording.audio"
        log.info("Received audio: %s, %d bytes, %s", filename, len(audio_bytes), file.content_type)

        wav_bytes = convert_to_wav_bytes(audio_bytes, filename)
        text = _transcribe_with_gemini(wav_bytes, language)

        if not text:
            return JSONResponse(
                status_code=200,
                content={"transcription": "", "error": "Could not understand audio. Please speak clearly."},
            )
        return JSONResponse(content={"transcription": text, "language": language})

    except httpx.HTTPStatusError as e:
        status = e.response.status_code
        log.error("Gemini transcription failed: HTTP %s", status)
        if status == 429:
            raise HTTPException(status_code=429, detail="Voice input is busy right now. Please try again in a minute or type your message.")
        raise HTTPException(status_code=503, detail="Voice input is temporarily unavailable. Please type your message.")
    except httpx.HTTPError as e:
        log.error("Gemini transcription network error: %s", type(e).__name__)
        raise HTTPException(status_code=503, detail="Voice input is temporarily unavailable. Please type your message.")
    except Exception:
        log.exception("Unexpected error while transcribing audio")
        raise HTTPException(status_code=500, detail="Transcription error. Please try again.")
