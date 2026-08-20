import asyncio
import os
import shutil
import subprocess
from playwright.async_api import async_playwright

FRONTEND_URL = os.environ.get(
    "FRONTEND_URL",
    "https://dataops-agent-frontend-574579030983.us-east1.run.app"
)

async def record():
    os.makedirs("./videos", exist_ok=True)
    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-setuid-sandbox"]
        )
        context = await browser.new_context(
            viewport={"width": 1280, "height": 720},
            record_video_dir="./videos",
            record_video_size={"width": 1280, "height": 720}
        )
        page = await context.new_page()
        
        print(f"Navigating to {FRONTEND_URL}...")
        await page.goto(FRONTEND_URL)
        await page.wait_for_timeout(2000)
        
        # Turn 1: Show status table
        print("Sending Turn 1: Pipelines status table...")
        await page.fill("#input", "Show me the pipelines you know about as a status table.")
        await page.click("button[type='submit']")
        
        # Wait for agent response
        await page.wait_for_selector(".msg.agent .bubble", timeout=60000)
        await page.wait_for_timeout(6000)
        
        # Turn 2: Compare failed run
        print("Sending Turn 2: Compare failed run with last successful run...")
        await page.fill("#input", "Compare the latest failed run of etl-user-events-v2 with the last successful run.")
        await page.click("button[type='submit']")
        await page.wait_for_timeout(10000)
        
        # Turn 3: Incident visualization
        print("Sending Turn 3: Incident visualization...")
        await page.fill("#input", "Generate an incident visualization for etl-user-events-v2 and show where it failed.")
        await page.click("button[type='submit']")
        await page.wait_for_timeout(15000)
        
        video_path = await page.video.path()
        await context.close()
        await browser.close()
        
        print(f"Recorded video saved to raw path: {video_path}")
        shutil.copy(video_path, "./demo_recording.webm")
        print("Copied video to ./demo_recording.webm")
        
        # Convert to GIF using ffmpeg
        print("Converting demo_recording.webm to demo.gif...")
        cmd = [
            "ffmpeg", "-y",
            "-i", "./demo_recording.webm",
            "-vf", "fps=10,scale=800:-1:flags=lanczos",
            "./demo.gif"
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode == 0:
            print("Successfully converted demo_recording.webm to ./demo.gif!")
        else:
            print(f"FFmpeg conversion notice: {res.stderr}")

if __name__ == "__main__":
    asyncio.run(record())
