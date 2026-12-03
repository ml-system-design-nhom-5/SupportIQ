/**
 * Checks that every UI flow repeats: axe on the current screen (UI-32), and no sideways scrolling
 * (UI-33).
 */
import AxeBuilder from "@axe-core/playwright";
import { expect, type Page } from "@playwright/test";

/**
 * Fail when axe finds a WCAG violation on the current screen.
 *
 * @param page - The page.
 */
export async function expectNoAccessibilityViolations(page: Page): Promise<void> {
  const results = await new AxeBuilder({ page }).analyze();

  expect(results.violations).toEqual([]);
}

/**
 * Fail when the page scrolls sideways at the current viewport width.
 *
 * @param page - The page.
 */
export async function expectNoSidewaysScrolling(page: Page): Promise<void> {
  const overflowWidth = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );

  expect(overflowWidth).toBeLessThanOrEqual(0);
}

/**
 * Fail when content runs past the window or past its column (UI-33): an element whose right edge
 * lies beyond the window, or a section whose content is wider than the section. Content inside a
 * box that scrolls sideways on its own, such as a wide table, is allowed past the edge of the box,
 * and so is text that is only for assistive technology.
 *
 * @param page - The page.
 */
export async function expectNoContentPastItsBox(page: Page): Promise<void> {
  const problems = await page.evaluate(() => {
    const found: string[] = [];
    const describe = (element: Element) =>
      `${element.tagName.toLowerCase()} "${(element.getAttribute("aria-label") ?? element.textContent).trim().slice(0, 40)}"`;
    const isInScrollBox = (element: Element) => {
      for (let parent = element.parentElement; parent !== null; parent = parent.parentElement) {
        const { overflowX } = getComputedStyle(parent);
        if (overflowX === "auto" || overflowX === "scroll") {
          return true;
        }
      }
      return false;
    };
    const isClipped = (element: Element) => {
      for (let parent = element.parentElement; parent !== null; parent = parent.parentElement) {
        const { overflowX } = getComputedStyle(parent);
        if (overflowX === "hidden" || overflowX === "clip") {
          return element.getBoundingClientRect().left >= parent.getBoundingClientRect().right;
        }
      }
      return false;
    };
    const viewportWidth = document.documentElement.clientWidth;
    for (const element of document.querySelectorAll("button, a, h1, h2, h3, p, table, input")) {
      const box = element.getBoundingClientRect();
      if (box.width <= 1 || isInScrollBox(element) || isClipped(element)) {
        continue;
      }
      if (box.right > viewportWidth + 1) {
        found.push(`past the window: ${describe(element)}`);
      }
    }
    for (const section of document.querySelectorAll("section")) {
      if (section.scrollWidth > section.clientWidth + 1) {
        found.push(`wider than its section: ${describe(section)}`);
      }
    }
    return found;
  });

  expect(problems).toEqual([]);
}
