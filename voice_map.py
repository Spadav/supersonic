import json
from pathlib import Path

OPENAI_TO_SUPERTONIC = {
    "alloy": "F1",
    "echo": "M1",
    "fable": "M2",
    "nova": "F2",
    "onyx": "M3",
    "shimmer": "F3",
}

NATIVE_VOICES = ["M1", "M2", "M3", "M4", "M5", "F1", "F2", "F3", "F4", "F5"]

# Directory where custom voice JSONs live
CUSTOM_VOICES_DIR = Path(__file__).parent / "voices"
CUSTOM_VOICES_DIR.mkdir(exist_ok=True)


def resolve_voice(name: str) -> str:
    """Resolve voice name to Supertonic voice identifier."""
    # Direct native match
    if name in NATIVE_VOICES:
        return name
    # OpenAI alias
    if name in OPENAI_TO_SUPERTONIC:
        return OPENAI_TO_SUPERTONIC[name]
    # Custom voice — returns path to JSON file
    json_path = CUSTOM_VOICES_DIR / f"{name}.json"
    if json_path.exists():
        return str(json_path)
    raise ValueError(
        f"Unknown voice '{name}'. Available: {', '.join(OPENAI_TO_SUPERTONIC.keys())}, "
        f"{', '.join(NATIVE_VOICES)}, {', '.join(list_custom_voice_names())}"
    )


def list_custom_voice_names() -> list:
    """List registered custom voice names (without .json extension)."""
    names = []
    for f in CUSTOM_VOICES_DIR.glob("*.json"):
        names.append(f.stem)
    return sorted(names)


def list_all_voices() -> dict:
    """Return full voice registry for API responses."""
    registry = {}
    for name, sv in OPENAI_TO_SUPERTONIC.items():
        registry[name] = {"name": name, "supertonic_voice": sv, "type": "openai_mapped"}
    for name in NATIVE_VOICES:
        registry[name] = {"name": name, "supertonic_voice": name, "type": "native"}
    for name in list_custom_voice_names():
        json_path = CUSTOM_VOICES_DIR / f"{name}.json"
        # Read metadata if present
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
        registry[name] = {
            "name": name,
            "supertonic_voice": str(json_path),
            "type": "custom",
            **meta,
        }
    return registry
