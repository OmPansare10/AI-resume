/**
 * Intelligent Dynamic Resume Layout Engine
 * -----------------------------------------
 * Measures actual rendered content and dynamically optimizes vertical spacing,
 * section margins, item gaps, bullet line-heights, and typography so that:
 * 1. Short resumes expand within readable font and spacing limits.
 * 2. Dense resumes are compacted against the A4 page height (1123px @ 96 DPI).
 * 3. Priority order strictly followed:
 *    - Normalize section margins and paragraph spacing.
 *    - Optimize line height within readable limits.
 *    - Adjust gaps between sections.
 *    - Adjust gaps between entries and bullet points.
 *    - Distribute remaining free space proportionally.
 *    - Gently scale font size only when necessary within safe readability limits.
 * 4. Never inserts blank paragraphs or simulates spacing with empty elements.
 * 5. Multi-page pagination avoids orphaned headings and splits cleanly.
 */

// Standard A4 Dimensions at 96 DPI (210mm x 297mm)
export const A4_HEIGHT_PX = 1123;
export const A4_WIDTH_PX = 794;

/**
 * Fit the actual A4 paper by changing typography and spacing, never by scaling.
 * Fill is measured inside the page padding, with min-height temporarily disabled.
 */
export function computeSinglePageLayout(container, options = {}) {
  if (!container?.style) {
    return { cssVars: {}, isOverflowing: false, overflowPx: 0, utilizationPct: 0, fitStatus: "normal" };
  }

  const targetHeight = options.targetHeight || A4_HEIGHT_PX;
  const previousMinHeight = container.style.minHeight;
  const values = { font: 10.5, line: 1.35, section: 10, bullet: 2, item: 3.5 };
  const vars = () => ({
    "--page-padding-y": "20px",
    "--page-padding-x": "48px",
    "--body-font-size": `${values.font}px`,
    "--body-line-height": values.line.toFixed(2),
    "--bullet-line-height": values.line.toFixed(2),
    "--section-gap": `${values.section}px`,
    "--bullet-gap": `${values.bullet}px`,
    "--item-gap": `${values.item}px`,
    "--section-title-margin-bottom": "2px",
    "--heading-font-size": "11px",
    "--name-font-size": "19px",
    "--header-margin-bottom": "6px"
  });
  const apply = () => {
    Object.entries(vars()).forEach(([key, value]) => container.style.setProperty(key, value));
  };
  const measure = () => {
    apply();
    const style = getComputedStyle(container);
    const padding = parseFloat(style.paddingTop) + parseFloat(style.paddingBottom);
    const usable = Math.max(1, targetHeight - padding - 2);
    const content = Math.max(0, container.scrollHeight - padding);
    return { content, usable, ratio: content / usable, height: container.scrollHeight };
  };
  try {
    container.style.minHeight = "0px";
    let current = measure();
    const rawHeight = current.height;

    if (current.ratio > 1) {
      while (current.ratio > 1 && values.font > 9.5) {
        values.font = Math.max(9.5, values.font - 0.25);
        current = measure();
      }
      while (current.ratio > 1 && (values.section > 2 || values.bullet > 0 || values.item > 1 || values.line > 1.16)) {
        values.section = Math.max(2, values.section - 0.5);
        values.bullet = Math.max(0, Math.round((values.bullet - 0.1) * 10) / 10);
        values.item = Math.max(1, Math.round((values.item - 0.1) * 10) / 10);
        values.line = Math.max(1.16, Math.round((values.line - 0.01) * 100) / 100);
        current = measure();
      }
    } else if (current.ratio < 0.92) {
      // Respect the 98% ceiling even when a single line wrap is a large step.
      const tryStep = (change, undo) => {
        change();
        const next = measure();
        if (next.ratio > 0.98) { undo(); current = measure(); return false; }
        current = next;
        return true;
      };
      while (current.ratio < 0.95 && (values.section < 22 || values.line < 1.50)) {
        const old = { ...values };
        if (!tryStep(() => {
          values.section = Math.min(22, values.section + 0.5);
          values.line = Math.min(1.50, Math.round((values.line + 0.01) * 100) / 100);
        }, () => Object.assign(values, old))) break;
      }
      while (current.ratio < 0.95 && values.font < 11.5) {
        const old = values.font;
        if (!tryStep(() => { values.font = Math.min(11.5, values.font + 0.25); },
          () => { values.font = old; })) break;
      }
    }

    const isOverflowing = current.ratio > 1;
    return {
      cssVars: vars(), isOverflowing,
      overflowPx: isOverflowing ? Math.ceil(current.content - current.usable) : 0,
      measuredHeight: current.height, rawHeight,
      utilizationPct: Math.round(current.ratio * 100),
      fitStatus: isOverflowing ? "overflow" : current.ratio < 0.95 ? "underfilled" : "balanced"
    };
  } finally {
    container.style.minHeight = previousMinHeight;
  }
}

/**
 * Calculates page breaks and spacing optimization for Multi-Page Resume (Resume 1).
 * Prevents orphaned section headings and project/experience titles near page edges.
 *
 * @param {HTMLElement} paper - The multi-page resume DOM element.
 * @param {number} pageHeight - Standard A4 height in pixels (default 1120px).
 * @returns {Object} Page break guides and estimated page count.
 */
export function computeMultiPageLayout(paper, pageHeight = 1120) {
  if (!paper) {
    return { estimatedPages: 1, pageBreaks: [], pageCount: 1 };
  }

  // Remove previous page break markers
  paper.querySelectorAll(".page-break-target").forEach((el) => {
    el.classList.remove("page-break-target");
  });

  const scrollH = paper.scrollHeight;
  const count = Math.max(1, Math.ceil(scrollH / pageHeight));

  if (count <= 1) {
    return { estimatedPages: 1, pageBreaks: [], pageCount: 1 };
  }

  const paperRect = paper.getBoundingClientRect();
  const pageThreshold = 1050; // Points before bottom margin where break should occur
  const BREAK_GAP = 54;

  const candidates = Array.from(
    paper.querySelectorAll(
      ".resume-paper-block, .resume-sec-title, .resume-exp-item, .resume-proj-item, .resume-edu-item"
    )
  );

  const breaks = [];
  let accumulatedShift = 0;

  for (let p = 1; p < count; p++) {
    const currentThreshold = (p - 1) * pageHeight + pageThreshold + accumulatedShift;
    let targetEl = null;

    for (let i = 0; i < candidates.length; i++) {
      const el = candidates[i];
      const elTop = el.getBoundingClientRect().top - paperRect.top;
      if (elTop >= currentThreshold) {
        targetEl = el;
        break;
      }
    }

    if (targetEl) {
      // 1. Prevent Orphaned Section Titles:
      if (targetEl.classList.contains("resume-sec-title")) {
        const parentBlock = targetEl.closest(".resume-paper-block");
        if (parentBlock) targetEl = parentBlock;
      }

      // 2. Prevent Orphaned Experience / Project Titles & Bullets:
      if (targetEl.tagName.toLowerCase() === "li") {
        const parentBlock = targetEl.closest(".resume-exp-item, .resume-proj-item");
        if (parentBlock) {
          targetEl = parentBlock;
        }
      }

      targetEl.classList.add("page-break-target");
      accumulatedShift += BREAK_GAP;

      const currentPaperRect = paper.getBoundingClientRect();
      const elRelTop = targetEl.getBoundingClientRect().top - currentPaperRect.top;
      const guideTop = Math.round(elRelTop - BREAK_GAP / 2);
      breaks.push({
        page: p,
        top: guideTop,
        label: `✂ Page ${p} End / Page ${p + 1} Start`
      });
    } else {
      breaks.push({
        page: p,
        top: Math.round(p * pageHeight + accumulatedShift),
        label: `✂ Page ${p} End / Page ${p + 1} Start`
      });
    }
  }

  return {
    estimatedPages: count,
    pageBreaks: breaks,
    pageCount: count
  };
}

/**
 * Normalizes any education object (even if degree and college fields were swapped during parsing)
 * into a standard 2-line executive layout matching Image 2:
 * Line 1: [Institution — Location] on Left, [Year/Duration] on Right
 * Line 2: [Degree - Score]
 */
export function formatEducationItem(edu) {
  if (!edu) {
    return {
      instLine: "",
      year: "",
      degreeLine: ""
    };
  }
  if (typeof edu !== "object") {
    return {
      instLine: String(edu || "").trim(),
      year: "",
      degreeLine: ""
    };
  }

  try {
    let rawInst = String(edu.institution || edu.university || edu.college || "").trim();
    let rawDeg = String(edu.degree || edu.degree_name || "").trim();
    let rawYear = String(edu.year || edu.duration || edu.graduation_year || "").trim();
    let rawScore = String(edu.score || edu.cgpa || edu.percentage || "").trim();
    let rawLoc = String(edu.location || "").trim();

    const isCollege = (s) => /college|university|polytechnic|institute|school|academy|vidyalaya/i.test(s);
    const isDegree = (s) => /bachelor|master|diploma|b\.e|btech|b\.tech|mtech|m\.tech|bca|mca|bsc|b\.sc|msc|m\.sc|phd|higher secondary|hsc|ssc|engineering in/i.test(s);

    // If rawDeg looks like college and rawInst looks like degree (or inverted), swap them
    if ((isCollege(rawDeg) && !isCollege(rawInst)) || (isDegree(rawInst) && !isDegree(rawDeg))) {
      const temp = rawDeg;
      rawDeg = rawInst;
      rawInst = temp;
    }

    // Extract year from rawInst if present
    const yearMatch = rawInst.match(/\b(20\d\d\s*[–—-—-]\s*20\d\d|20\d\d)\b/);
    if (yearMatch) {
      if (!rawYear) rawYear = yearMatch[1].replace(/\s+/g, "").replace("-", "–");
      rawInst = rawInst.replace(yearMatch[0], "").replace(/\s{2,}/g, " ").trim();
    }

    // Extract year from rawDeg if present
    const degYearMatch = rawDeg.match(/\b(20\d\d\s*[–—-—-]\s*20\d\d|20\d\d)\b/);
    if (degYearMatch) {
      if (!rawYear) rawYear = degYearMatch[1].replace(/\s+/g, "").replace("-", "–");
      rawDeg = rawDeg.replace(degYearMatch[0], "").replace(/\s{2,}/g, " ").trim();
    }

    rawInst = rawInst.replace(/[–—\-,\s]+$/, "").trim();

    if (rawLoc && !rawInst.toLowerCase().includes(rawLoc.toLowerCase())) {
      rawInst = `${rawInst} — ${rawLoc}`;
    }

    // Extract score from rawDeg if present
    const scoreMatch = rawDeg.match(/\b(?:CGPA[:\s]*)?(\d{1,2}(?:\.\d{1,2})?(?:%|\s*CGPA)?)\s*$/i);
    if (scoreMatch && !rawScore) {
      rawScore = scoreMatch[1];
      rawDeg = rawDeg.slice(0, scoreMatch.index).trim();
    }

    rawDeg = rawDeg.replace(/[–—\-,\s]+$/, "").trim();
    rawYear = rawYear.replace(/[()]/g, "").trim();
    rawScore = rawScore.replace(/^Score[:\s]*/i, "").trim();

    let degreeLine = rawDeg;
    if (rawScore) {
      if (!degreeLine.includes(rawScore)) {
        degreeLine = `${degreeLine} - ${rawScore}`;
      }
    }

    return {
      instLine: rawInst,
      year: rawYear,
      degreeLine: degreeLine
    };
  } catch (err) {
    console.error("formatEducationItem safe fallback:", err);
    return {
      instLine: String(edu.institution || edu.university || edu.college || ""),
      year: String(edu.year || edu.duration || ""),
      degreeLine: String(edu.degree || "")
    };
  }
}

/**
 */
export function cleanBulletText(text) {
  if (!text) return "";
  let s = String(text).replace(/[\r\n]+/g, " ").trim();
  // Replace internal multiple dots/ellipses ('...', '..', '…') with a single '.'
  s = s.replace(/(\.{2,}|…)+/g, ".").trim();
  // Clean accidental ',.' or ';.' or ':.' artifacts
  s = s.replace(/[,;:\-–—\s]+\.+$/g, "").trim();
  // Strip trailing punctuation/periods before checking dangling words
  s = s.replace(/[.,;:\-–—\s]+$/g, "").trim();
  // Strip dangling prepositions or conjunctions left by broken truncations (e.g. 'and', 'with', 'from', 'to')
  s = s.replace(/\s+\b(and|or|with|to|from|via|by|in|for|of|the|a|an)\s*$/i, "").trim();
  // Strip any trailing punctuation or whitespace and guarantee exactly one period
  s = s.replace(/[.,;:\-–—\s]+$/g, "").trim();
  if (s) {
    s += ".";
  }
  return s;
}
