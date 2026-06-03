import os
import asyncio
import logging
import re
from typing import Optional, Dict, Tuple
from playwright.async_api import async_playwright, BrowserContext, Page, Playwright

logger = logging.getLogger(__name__)

# Base session storage directory
SESSION_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "browser_sessions"))
os.makedirs(SESSION_DIR, exist_ok=True)

class BrowserBotManager:
    def __init__(self):
        self.playwright: Optional[Playwright] = None
        self.contexts: Dict[str, BrowserContext] = {}
        self.pages: Dict[str, Page] = {}
        self.locks: Dict[str, asyncio.Lock] = {
            "chatgpt": asyncio.Lock(),
            "gemini": asyncio.Lock()
        }

    async def init_playwright(self):
        if not self.playwright:
            self.playwright = await async_playwright().start()

    async def get_session_path(self, provider: str) -> str:
        path = os.path.join(SESSION_DIR, provider)
        os.makedirs(path, exist_ok=True)
        return path

    async def launch_headed_browser(self, provider: str) -> str:
        """Launch a headed browser for the user to log in."""
        await self.init_playwright()
        
        async with self.locks[provider]:
            # Close existing session if open
            await self.close_session(provider)
            
            session_path = await self.get_session_path(provider)
            url = "https://chatgpt.com" if provider == "chatgpt" else "https://gemini.google.com"
            
            logger.info(f"Launching headed browser for {provider} using session at {session_path}")
            
            context = await self.playwright.chromium.launch_persistent_context(
                user_data_dir=session_path,
                headless=False,
                args=["--no-sandbox", "--disable-setuid-sandbox"],
                viewport={"width": 1280, "height": 800}
            )
            
            page = context.pages[0] if context.pages else await context.new_page()
            await page.goto(url)
            
            self.contexts[provider] = context
            self.pages[provider] = page
            
            return f"Headed browser opened for {provider}. Please log in in the opened browser window."

    async def close_session(self, provider: str):
        """Close the active context and page for a provider."""
        if provider in self.pages:
            try:
                await self.pages[provider].close()
            except Exception:
                pass
            del self.pages[provider]
            
        if provider in self.contexts:
            try:
                await self.contexts[provider].close()
            except Exception:
                pass
            del self.contexts[provider]

    async def ensure_active_page(self, provider: str, headless: bool = True) -> Page:
        """Return the active page, or launch a headless/headed context if not running."""
        await self.init_playwright()
        
        if provider in self.pages:
            # Check if page is closed
            try:
                if not self.pages[provider].is_closed():
                    return self.pages[provider]
            except Exception:
                pass
            await self.close_session(provider)
            
        session_path = await self.get_session_path(provider)
        url = "https://chatgpt.com" if provider == "chatgpt" else "https://gemini.google.com"
        
        logger.info(f"Launching background context (headless={headless}) for {provider} using session at {session_path}")
        
        context = await self.playwright.chromium.launch_persistent_context(
            user_data_dir=session_path,
            headless=headless,
            args=["--no-sandbox", "--disable-setuid-sandbox"],
            viewport={"width": 1280, "height": 800}
        )
        
        page = context.pages[0] if context.pages else await context.new_page()
        await page.goto(url)
        
        self.contexts[provider] = context
        self.pages[provider] = page
        return page

    async def check_login_status(self, provider: str) -> Tuple[bool, str]:
        """Check if the user is authenticated in the browser session."""
        try:
            # Quick check headlessly first
            page = await self.ensure_active_page(provider, headless=True)
            await page.wait_for_timeout(3000) # wait for page load / redirect
            
            current_url = page.url
            logger.info(f"Check login for {provider}. Current URL: {current_url}")
            
            if provider == "chatgpt":
                # Check for prompt input box
                textbox = await page.query_selector("textarea#prompt-textarea, [role='textbox']")
                if textbox:
                    return True, "Authenticated"
                return False, "Not authenticated (prompt box not found)"
                
            elif provider == "gemini":
                # Check for gemini prompt editor
                textbox = await page.query_selector("div.ql-editor, [role='textbox'], textarea")
                # Also verify if we are not on login page
                if "gemini.google.com" in current_url and textbox:
                    return True, "Authenticated"
                return False, "Not authenticated (not on gemini workspace or prompt box not found)"
                
        except Exception as e:
            logger.error(f"Error checking login status for {provider}: {e}")
            return False, f"Error: {str(e)}"
            
        return False, "Unknown state"

    async def execute_prompt(self, provider: str, prompt: str, wait_timeout_sec: int = 120) -> str:
        """Send a prompt to ChatGPT/Gemini and copy the response."""
        async with self.locks[provider]:
            page = await self.ensure_active_page(provider, headless=True)
            
            logger.info(f"Executing prompt on {provider} (length={len(prompt)})...")
            
            if provider == "chatgpt":
                # 1. Wait for prompt textarea
                selector = "textarea#prompt-textarea"
                try:
                    await page.wait_for_selector(selector, timeout=10000)
                except Exception:
                    raise Exception("ChatGPT prompt textarea not found. Are you logged in? Please open the browser and log in first.")
                
                # 2. Focus and fill prompt
                textarea = page.locator(selector)
                await textarea.focus()
                await textarea.fill(prompt)
                await page.wait_for_timeout(500)
                
                # 3. Press Enter or click send button
                send_selector = "button[data-testid='send-button']"
                send_btn = await page.query_selector(send_selector)
                if send_btn and await send_btn.is_enabled():
                    await send_btn.click()
                else:
                    await textarea.press("Enter")
                
                logger.info("Sent prompt to ChatGPT. Waiting for completion...")
                await page.wait_for_timeout(3000) # wait for generation to start
                
                # 4. Wait for generation to finish
                # We can check that the stop button disappears or the send button becomes active/enabled again.
                # In newer ChatGPT UI, the send button disappears or becomes a stop button.
                # Let's poll for the assistant response completion.
                # Alternatively, we can check if the response content has stabilized (i.e. not changed for 4 seconds).
                last_response_text = ""
                stable_cycles = 0
                for _ in range(wait_timeout_sec):
                    await page.wait_for_timeout(1000)
                    
                    # Fetch all markdown / assistant responses
                    responses = await page.query_selector_all("div.markdown, div.prose, [data-message-author-role='assistant']")
                    if not responses:
                        continue
                    
                    current_text = await responses[-1].inner_text()
                    if current_text and current_text == last_response_text:
                        stable_cycles += 1
                        if stable_cycles >= 4: # unchanged for 4 seconds, generation likely done
                            break
                    else:
                        last_response_text = current_text
                        stable_cycles = 0
                
                if not last_response_text:
                    raise Exception("No response received from ChatGPT.")
                return last_response_text

            elif provider == "gemini":
                # 1. Wait for prompt container
                selector = "div.ql-editor, [role='textbox'], textarea"
                try:
                    await page.wait_for_selector(selector, timeout=10000)
                except Exception:
                    raise Exception("Gemini prompt input not found. Are you logged in? Please open the browser and log in first.")
                
                # 2. Fill prompt
                textarea = page.locator(selector)
                await textarea.focus()
                await textarea.fill(prompt)
                await page.wait_for_timeout(500)
                
                # 3. Click send button
                send_selectors = [
                    "button.send-button",
                    "button[aria-label*='Send']",
                    "button[aria-label*='Submit']",
                    ".send-button-container button"
                ]
                clicked = False
                for sel in send_selectors:
                    btn = await page.query_selector(sel)
                    if btn:
                        await btn.click()
                        clicked = True
                        break
                if not clicked:
                    await textarea.press("Enter")
                
                logger.info("Sent prompt to Gemini. Waiting for completion...")
                await page.wait_for_timeout(3000)
                
                # 4. Wait for response stabilization
                last_response_text = ""
                stable_cycles = 0
                for _ in range(wait_timeout_sec):
                    await page.wait_for_timeout(1000)
                    
                    # Gemini responses are inside message-content or model-turn or class markdown
                    responses = await page.query_selector_all("message-content, div.message-content, div.response-content, div.model-turn")
                    if not responses:
                        continue
                    
                    current_text = await responses[-1].inner_text()
                    if current_text and current_text == last_response_text:
                        stable_cycles += 1
                        if stable_cycles >= 4:
                            break
                    else:
                        last_response_text = current_text
                        stable_cycles = 0
                        
                if not last_response_text:
                    raise Exception("No response received from Gemini.")
                return last_response_text
                
            else:
                raise ValueError(f"Unknown provider: {provider}")

# Global instance
bot_manager = BrowserBotManager()
