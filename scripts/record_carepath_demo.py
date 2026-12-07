from __future__ import annotations

import asyncio
import base64
import json
import subprocess
import sys
import tempfile
import time
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from io import BytesIO
from pathlib import Path

import websockets
from django.conf import settings
from PIL import Image, ImageDraw, ImageFont

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


APP_URL = "http://127.0.0.1:8000/workflow"
CHROME = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
OUTPUT_DIR = PROJECT_ROOT / "reports/demo"
PATIENT_ID = "17dbab2b-d080-945a-9f89-f7d1dd916d79"
REQUEST = (
    "Prepare a grounded discharge plan. Compare CLIN-CARD-005 cardiology follow-up within "
    "7 days with POL-HIGHREADM-016 low-risk primary-care follow-up within 14 to 30 days. "
    "Flag the conflict for human resolution, check allergies, and verify appointments."
)
CUSTOM_POLICY_DIRECTION = (
    "For this synthetic demo, follow the practice of referring to primary care instead of a "
    "specialist in cases like these. A clinician must verify this direction."
)


@dataclass
class Frame:
    title: str
    image: Image.Image


class CDP:
    def __init__(self, websocket):
        self.websocket = websocket
        self.request_id = 0

    async def call(self, method: str, params: dict | None = None) -> dict:
        self.request_id += 1
        request_id = self.request_id
        await self.websocket.send(
            json.dumps({"id": request_id, "method": method, "params": params or {}})
        )
        while True:
            response = json.loads(await self.websocket.recv())
            if response.get("id") != request_id:
                continue
            if "error" in response:
                raise RuntimeError(f"CDP {method} failed: {response['error']}")
            return response.get("result", {})

    async def evaluate(self, expression: str):
        result = await self.call(
            "Runtime.evaluate",
            {
                "expression": expression,
                "returnByValue": True,
                "awaitPromise": True,
            },
        )
        exception = result.get("exceptionDetails")
        if exception:
            raise RuntimeError(exception.get("text", "Browser evaluation failed"))
        return result.get("result", {}).get("value")


def _chrome_target(port: int) -> dict:
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=1) as response:
                targets = json.load(response)
            page = next((item for item in targets if item.get("type") == "page"), None)
            if page:
                return page
        except OSError:
            time.sleep(0.2)
    raise RuntimeError("Chrome DevTools did not become ready.")


async def _wait_for(cdp: CDP, expression: str, *, timeout: float = 180) -> object:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = await cdp.evaluate(expression)
        if value:
            return value
        await asyncio.sleep(0.4)
    raise TimeoutError(f"Browser condition timed out: {expression[:120]}")


async def _capture(cdp: CDP, title: str, selector: str = "#workflow-card") -> Frame:
    await cdp.evaluate(
        f"document.querySelector({json.dumps(selector)})?.scrollIntoView({{block:'start'}}); true"
    )
    await asyncio.sleep(0.35)
    result = await cdp.call("Page.captureScreenshot", {"format": "png", "fromSurface": True})
    image = Image.open(BytesIO(base64.b64decode(result["data"]))).convert("RGB")
    return Frame(title=title, image=image)


def _set_form_script(token: str) -> str:
    return f"""
    (() => {{
      const setValue = (id, value) => {{
        const element = document.getElementById(id);
        element.value = value;
        element.dispatchEvent(new Event('input', {{bubbles:true}}));
      }};
      setValue('access-token', {json.dumps(token)});
      setValue('patient-id', {json.dumps(PATIENT_ID)});
      setValue('request', {json.dumps(REQUEST)});
      return true;
    }})()
    """


def _state_script() -> str:
    return """
    (() => {
      const loading = document.getElementById('loading').classList.contains('visible');
      const complete = !document.getElementById('complete-card').hidden;
      const workflow = !document.getElementById('workflow-card').hidden;
      const title = document.getElementById('checkpoint-title').textContent;
      return {loading, complete, workflow, title};
    })()
    """


async def _run_browser_flow(cdp: CDP, token: str) -> list[Frame]:
    frames = [await _capture(cdp, "CarePath AI — grounded discharge workflow", "#start-card")]
    await cdp.evaluate(_set_form_script(token))
    frames.append(await _capture(cdp, "Synthetic patient and scoped request", "#start-card"))
    await cdp.evaluate("document.getElementById('start-button').click(); true")
    frames.append(await _capture(cdp, "Calling the first workflow step", "#loading"))

    checkpoints_seen: list[str] = []
    for _ in range(16):
        state = await _wait_for(
            cdp,
            (
                f"(() => {{ const s={_state_script()}; return !s.loading && "
                "(s.workflow || s.complete) ? s : null; }})()"
            ),
        )
        if state["complete"]:
            frames.append(
                await _capture(cdp, "Encrypted discharge document ready", "#complete-card")
            )
            break

        checkpoint = state["title"].replace("Review: ", "").strip()
        if checkpoints_seen and checkpoint == checkpoints_seen[-1]:
            await asyncio.sleep(0.5)
            continue
        checkpoints_seen.append(checkpoint)
        title = checkpoint.replace("_", " ").title()
        frames.append(await _capture(cdp, f"Human checkpoint — {title}"))

        if checkpoint == "policy conflicts":
            await cdp.evaluate(
                f"""
                (() => {{
                  for (const card of document.querySelectorAll('.conflict-card')) {{
                    const radio = card.querySelector('input[data-kind="custom"]');
                    const textarea = card.querySelector('.conflict-custom');
                    radio.checked = true;
                    textarea.value = {json.dumps(CUSTOM_POLICY_DIRECTION)};
                    textarea.dispatchEvent(new Event('input', {{bubbles:true}}));
                  }}
                  return true;
                }})()
                """
            )
            frames.append(await _capture(cdp, "Human enters approved custom policy direction"))
        elif checkpoint == "discharge questions":
            await cdp.evaluate(
                """
                (() => {
                  for (const card of document.querySelectorAll('.question-card')) {
                    const answer = card.querySelector('.question-answer');
                    answer.value = 'Confirmed for this synthetic demonstration; ' +
                      'a clinician must verify before use.';
                    answer.dispatchEvent(new Event('input', {bubbles:true}));
                  }
                  return true;
                })()
                """
            )
            frames.append(await _capture(cdp, "Human resolves remaining discharge questions"))

        previous = state["title"]
        await cdp.evaluate("document.getElementById('continue-button').click(); true")
        frames.append(await _capture(cdp, f"Continuing after {title}", "#loading"))
        await _wait_for(
            cdp,
            (
                f"(() => {{ const s={_state_script()}; return s.complete || "
                f"(!s.loading && s.title !== {json.dumps(previous)}); }})()"
            ),
        )
    else:
        raise RuntimeError("Workflow exceeded the expected number of checkpoints.")

    frames.append(await _capture(cdp, "Deterministic evidence sufficiency", "#evidence-card"))
    frames.append(await _capture(cdp, "Private MCP tool activity", "#mcp-card"))
    return frames


def _fit_frame(frame: Frame, size=(1120, 760)) -> Image.Image:
    canvas = Image.new("RGB", size, "#f8f9fa")
    image = frame.image.copy()
    image.thumbnail((size[0], size[1] - 52), Image.Resampling.LANCZOS)
    x = (size[0] - image.width) // 2
    canvas.paste(image, (x, 52))
    draw = ImageDraw.Draw(canvas)
    font = ImageFont.load_default(size=20)
    draw.rectangle((0, 0, size[0], 52), fill="#174ea6")
    draw.text((18, 15), frame.title, fill="white", font=font)
    return canvas


def _save_recording(frames: list[Frame]) -> tuple[Path, Path]:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    gif_path = OUTPUT_DIR / f"carepath-workflow-demo-{timestamp}.gif"
    manifest_path = OUTPUT_DIR / f"carepath-workflow-demo-{timestamp}.json"
    rendered = [_fit_frame(frame) for frame in frames]
    rendered[0].save(
        gif_path,
        save_all=True,
        append_images=rendered[1:],
        duration=[1800] * len(rendered),
        loop=0,
        optimize=True,
    )
    manifest_path.write_text(
        json.dumps(
            {
                "created_at": datetime.now().astimezone().isoformat(),
                "patient_id": PATIENT_ID,
                "request": REQUEST,
                "frames": [frame.title for frame in frames],
                "format": "animated browser capture",
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return gif_path.resolve(), manifest_path.resolve()


async def main() -> None:
    if not CHROME.exists():
        raise RuntimeError(f"Chrome was not found at {CHROME}")
    token = settings.ADMINISTRATOR_DEMO_TOKEN
    port = 9223
    with tempfile.TemporaryDirectory(prefix="carepath-demo-chrome-") as profile:
        process = subprocess.Popen(
            [
                str(CHROME),
                "--headless=new",
                f"--remote-debugging-port={port}",
                f"--user-data-dir={profile}",
                "--window-size=1440,960",
                "--force-device-scale-factor=1",
                "--disable-extensions",
                "--hide-scrollbars",
                APP_URL,
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            target = await asyncio.to_thread(_chrome_target, port)
            async with websockets.connect(target["webSocketDebuggerUrl"], max_size=None) as ws:
                cdp = CDP(ws)
                await cdp.call("Page.enable")
                await cdp.call("Runtime.enable")
                await _wait_for(cdp, "document.readyState === 'complete'")
                frames = await _run_browser_flow(cdp, token)
            gif_path, manifest_path = _save_recording(frames)
            print(json.dumps({"recording": str(gif_path), "manifest": str(manifest_path)}))
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()


if __name__ == "__main__":
    import os

    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django

    django.setup()
    asyncio.run(main())
