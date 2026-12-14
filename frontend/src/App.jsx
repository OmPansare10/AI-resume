import { useState, useEffect, useRef, useReducer, useCallback } from "react";

import "./App.css";
import { computeSinglePageLayout, computeMultiPageLayout, formatEducationItem, cleanBulletText } from "./utils/resumeLayoutEngine";
import { ResumeSectionErrorBoundary } from "./ErrorBoundary";
import { ResumeCopilotChat } from "./components/ResumeCopilotChat";
import { EditableResumeText } from "./components/EditableResumeText";
import {
  findResumeTargetForNode,
  isRangeInsideContainer,
  resolveActiveResumeSelection,
  applyFontSizeDeltaToRange,
  applyFontFamilyToRange
} from "./utils/selectionFormatting";

// Safe array helper to prevent any unhandled render crashes or blank spaces
const safeArray = (val) => {
  if (!val) return [];
  if (Array.isArray(val)) {
    return val
      .map((item) => (typeof item === "string" ? item.replace(/[\r\n]+/g, " ").trim() : item))
      .filter((item) => item !== null && item !== undefined && item !== "");
  }
  if (typeof val === "string") return val.split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
  if (typeof val === "object") {
    try {
      return Object.values(val)
        .flat()
        .map((item) => (typeof item === "string" ? item.replace(/[\r\n]+/g, " ").trim() : item))
        .filter((item) => item !== null && item !== undefined && item !== "");
    } catch {
      return [];
    }
  }
  return [];
};

// Candidate name normalization: collapses duplicate whitespace & enforces executive uppercase serif formatting
const formatCandidateName = (name) => {
  if (!name) return "CANDIDATE NAME";
  try {
    const s = String(name).replace(/\s+/g, " ").trim();
    if (!s) return "CANDIDATE NAME";
    return s.toUpperCase();
  } catch {
    return String(name || "CANDIDATE NAME").toUpperCase();
  }
};

// Phone number formatting (standard clean grouping e.g. +91 92849 75854)
const formatPhoneDisplay = (phone) => {
  if (!phone) return "";
  try {
    const s = String(phone).trim();
    const digits = s.replace(/\D/g, "");
    if (digits.length === 10) {
      return `+91 ${digits.slice(0, 5)} ${digits.slice(5)}`;
    }
    if (digits.length === 12 && digits.startsWith("91")) {
      return `+91 ${digits.slice(2, 7)} ${digits.slice(7)}`;
    }
    if (s.startsWith("+") && digits.length === 11 && digits.startsWith("9")) {
      return `+91 ${digits.slice(1, 6)} ${digits.slice(6)}`;
    }
    return s;
  } catch {
    return String(phone || "");
  }
};

// Normalized contact parser that handles both objects and raw delimited strings
const getNormalizedContact = (rawContact) => {
  if (!rawContact) return { email: "", phone: "", location: "", linkedin: "", github: "" };
  try {
    if (typeof rawContact === "object") {
      return {
        email: String(rawContact.email || "").trim(),
        phone: String(rawContact.phone || "").trim(),
        location: String(rawContact.location || "").trim(),
        linkedin: String(rawContact.linkedin || "").trim(),
        github: String(rawContact.github || "").trim()
      };
    }
    if (typeof rawContact === "string") {
      const parts = rawContact.split(/[|•,\n]/).map((s) => s.trim()).filter(Boolean);
      const out = { email: "", phone: "", location: "", linkedin: "", github: "" };
      for (const part of parts) {
        if (part.includes("@")) {
          out.email = part;
        } else if (/\b(linkedin\.com|linkedin)\b/i.test(part)) {
          out.linkedin = part;
        } else if (/\b(github\.com|github)\b/i.test(part)) {
          out.github = part;
        } else if (/\d{5,}/.test(part)) {
          out.phone = part;
        } else if (/pune|mumbai|delhi|bangalore|hyderabad|chennai|noida|gurgaon|maharashtra|india/i.test(part)) {
          out.location = part;
        } else if (!out.location) {
          out.location = part;
        }
      }
      return out;
    }
  } catch (err) {
    console.warn("getNormalizedContact safe fallback:", err);
  }
  return { email: "", phone: "", location: "", linkedin: "", github: "" };
};
const CLOUD_API_BASE = "https://ai-resume-nset.onrender.com/api";
const rawEnvUrl = (import.meta.env.VITE_API_BASE_URL || "").trim();
const hasRealEnvUrl = rawEnvUrl && !rawEnvUrl.includes("YOUR-RENDER-URL") && rawEnvUrl.startsWith("http");
const isLocalhost = typeof window !== "undefined" && 

  (window.location.hostname === "localhost" || window.location.hostname === "127.0.0.1");
const API_BASE = hasRealEnvUrl 

  ? rawEnvUrl 

  : (isLocalhost ? `http://${window.location.hostname}:8001/api` : CLOUD_API_BASE);
const QUICK_PROMPTS = [

  "Fit strictly onto 1 page (A4) matching single-page format",

  "Keep authentic internship names, tailor descriptions",

  "Switch project database to MongoDB & Redis",

  "Emphasize Python and FastAPI microservices in bullets",

  "Add AWS Solutions Architect certification",

  "Make experience bullet points more metrics-driven"

];

const SINGLE_PAGE_QUICK_PROMPTS = [
  "Ensure 3 crisp bullet points per internship & project",
  "Make professional summary at least 3 lines",
  "Sync all sections cleanly from multi-page resume above",
  "Switch project database to MongoDB & Redis",
  "Emphasize Python and FastAPI microservices in bullets",
  "Add AWS Solutions Architect certification"
];

const formatContactUrlDisplay = (rawUrl) => {
  if (!rawUrl) return "";
  return String(rawUrl)
    .trim()
    .replace(/^https?:\/\/(?:www\.)?/i, "")
    .replace(/\/+$/, "");
};

const buildAtsFilename = (resumeObj, analysisObj, ext) => {
  const rawName = String(resumeObj?.name || "Candidate Resume").trim();
  const nameTokens = rawName
    .split(/\s+/)
    .map((t) => t.replace(/[^A-Za-z0-9]/g, ""))
    .filter(Boolean)
    .map((t) => t.charAt(0).toUpperCase() + t.slice(1).toLowerCase());
  const nameSlug =
    nameTokens.length >= 2
      ? `${nameTokens[0]}_${nameTokens[nameTokens.length - 1]}`
      : nameTokens[0] || "Candidate";

  const rawRole = String(
    resumeObj?.job_title ||
      resumeObj?.target_role ||
      analysisObj?.job_title ||
      resumeObj?.tailoring_metadata?.target_role ||
      resumeObj?.experience?.[0]?.role ||
      "Resume"
  ).trim();
  const roleTokens = rawRole
    .split(/\s+/)
    .map((t) => t.replace(/[^A-Za-z0-9]/g, ""))
    .filter(Boolean)
    .slice(0, 5)
    .map((t) => t.charAt(0).toUpperCase() + t.slice(1).toLowerCase());
  const roleSlug = roleTokens.join("_") || "Resume";
  return `${nameSlug}_${roleSlug}.${ext}`;
};

const MAX_RESUME_HISTORY = 30;

const CORE_RESUME_SECTIONS = [
  "name",
  "contact",
  "summary",
  "skills",
  "experience",
  "projects",
  "education",
  "certifications"
];

function validateResumeSections(currentResume, nextResume) {
  if (!nextResume || typeof nextResume !== "object" || Array.isArray(nextResume)) {
    return "Invalid resume JSON object returned by AI.";
  }
  if (!currentResume || typeof currentResume !== "object") {
    return null;
  }
  for (const sec of CORE_RESUME_SECTIONS) {
    if (currentResume[sec] === undefined || currentResume[sec] === null) continue;
    if (nextResume[sec] === undefined || nextResume[sec] === null) {
      return `Missing resume section: ${sec}`;
    }
    const val = nextResume[sec];
    if (sec === "name" && (typeof val !== "string" || (String(currentResume[sec]).trim() && !val.trim()))) {
      return "Resume name cannot be empty.";
    }
    if (sec === "summary" && typeof val !== "string") {
      return "Resume summary must be text.";
    }
    if (sec === "contact" && (typeof val !== "object" || Array.isArray(val))) {
      return "Resume contact must be an object.";
    }
    if (sec === "skills" && typeof val !== "object") {
      return "Resume skills must be an object or list.";
    }
    if ((sec === "experience" || sec === "projects" || sec === "education" || sec === "certifications") && !Array.isArray(val)) {
      return `Resume section '${sec}' must be a list.`;
    }
  }
  return null;
}

function parseExplicitLockOverrides(userInstruction = "") {
  const text = String(userInstruction || "").trim();
  if (!text) {
    return { company: false, role: false, dates: false, location: false };
  }
  const action = "(?:change|update|edit|rename|replace|modify|set|correct|fix|switch|override)";
  return {
    company: new RegExp(`\\b${action}\\b[^.\\n]{0,45}\\b(?:company|employer|organization)\\b|\\b(?:company|employer)\\s*(?:name\\s*)?(?:to|as|=|:)\\b`, "i").test(text),
    role: new RegExp(`\\b${action}\\b[^.\\n]{0,45}\\b(?:job\\s*title|role|title|designation|position)\\b|\\b(?:job\\s*title|role|title)\\s*(?:to|as|=|:)\\b`, "i").test(text),
    dates: new RegExp(`\\b${action}\\b[^.\\n]{0,45}\\b(?:dates?|duration|timeline|start\\s*date|end\\s*date|period)\\b|\\b(?:dates?|duration)\\s*(?:to|as|=|:)\\b`, "i").test(text),
    location: new RegExp(`\\b${action}\\b[^.\\n]{0,45}\\b(?:location|city)\\b|\\b(?:location|city)\\s*(?:to|as|=|:)\\b`, "i").test(text),
  };
}

function enforceLocks(nextResume, masterResumeOrLocks, userInstruction = "") {
  if (!nextResume || typeof nextResume !== "object") return nextResume;

  const masterExp = Array.isArray(masterResumeOrLocks?.experience)
    ? masterResumeOrLocks.experience
    : Array.isArray(masterResumeOrLocks)
    ? masterResumeOrLocks
    : Array.isArray(nextResume.locked_fields)
    ? nextResume.locked_fields
    : [];

  if (masterExp.length === 0 || !Array.isArray(nextResume.experience)) {
    return nextResume;
  }

  const overrides = parseExplicitLockOverrides(userInstruction);
  const normalizeStr = (v) => String(v || "").trim().toLowerCase();

  const lockedExperience = nextResume.experience.map((item, idx) => {
    if (!item || typeof item !== "object") return item;
    const itemComp = normalizeStr(item.company);
    const itemRole = normalizeStr(item.role || item.title);
    const matched =
      masterExp.find((m) => m?.company && normalizeStr(m.company) === itemComp) ||
      masterExp.find((m) => (m?.role || m?.title) && normalizeStr(m.role || m.title) === itemRole) ||
      masterExp[idx];
    if (!matched) return item;

    const lockedComp = !overrides.company && matched.company ? matched.company : item.company;
    const lockedRole = !overrides.role && (matched.role || matched.title) ? (matched.role || matched.title) : (item.role || item.title || "");
    const lockedDates = !overrides.dates && (matched.dates || matched.duration) ? (matched.dates || matched.duration) : (item.duration || item.dates || "");
    const lockedLocation = !overrides.location && matched.location ? matched.location : (item.location || "");

    return {
      ...item,
      company: lockedComp,
      role: lockedRole,
      ...(item.title !== undefined ? { title: lockedRole } : {}),
      duration: lockedDates,
      ...(item.dates !== undefined ? { dates: lockedDates } : {}),
      location: lockedLocation
    };
  });

  return {
    ...nextResume,
    experience: lockedExperience,
    ...(masterResumeOrLocks?.locked_fields
      ? { locked_fields: masterResumeOrLocks.locked_fields }
      : {})
  };
}

function resumeHistoryReducer(state, action) {
  switch (action.type) {
    case "INIT":
      return { past: [], present: action.payload || null, future: [] };
    case "COMMIT": {
      const next =
        typeof action.payload === "function"
          ? action.payload(state.present)
          : action.payload;
      if (!next || next === state.present) return state;
      const nextPast = state.present
        ? [...state.past.slice(-(MAX_RESUME_HISTORY - 1)), state.present]
        : state.past;
      return { past: nextPast, present: next, future: [] };
    }
    case "UNDO": {
      if (state.past.length === 0) return state;
      const previous = state.past[state.past.length - 1];
      const nextPast = state.past.slice(0, -1);
      const nextFuture = state.present
        ? [state.present, ...state.future.slice(0, MAX_RESUME_HISTORY - 1)]
        : state.future;
      return { past: nextPast, present: previous, future: nextFuture };
    }
    case "REDO": {
      if (state.future.length === 0) return state;
      const next = state.future[0];
      const nextFuture = state.future.slice(1);
      const nextPast = state.present
        ? [...state.past.slice(-(MAX_RESUME_HISTORY - 1)), state.present]
        : state.past;
      return { past: nextPast, present: next, future: nextFuture };
    }
    default:
      return state;
  }
}

function App() {

  // Input states

  const [jdMethod, setJdMethod] = useState("text");
  const [jdText, setJdText] = useState("");
  const [jdLink, setJdLink] = useState("");
  const [resume, setResume] = useState(null);

  // Candidate & project photos state (supports multiple photos, upload & clipboard paste Ctrl+V)
  const [candidatePhoto, setCandidatePhoto] = useState(null);
  const [includePhotoInExport, setIncludePhotoInExport] = useState(false);
  const [additionalPhotos, setAdditionalPhotos] = useState([]); // [ { id, dataUrl, name, size } ]

  const [photoPasteNotice, setPhotoPasteNotice] = useState("");

  // Workflow states

  // 'idle' | 'uploading' | 'processing_jd' | 'extracting_resume' | 'ai_analysis' | 'generating' | 'completed' | 'error'

  const [appState, setAppState] = useState("idle");
  const [statusMessage, setStatusMessage] = useState("");
  const [errorMessage, setErrorMessage] = useState("");

  // Extracted raw texts

  const [extractedJd, setExtractedJd] = useState("");
  const [, setExtractedResume] = useState("");

  // Output data — ONE shared resumeData JSON state + unified Undo/Redo history
  const [masterResume, setMasterResume] = useState(null);
  const [isParsingMaster, setIsParsingMaster] = useState(false);
  const [isProjectBankExpanded, setIsProjectBankExpanded] = useState(true);
  const [analysisData, setAnalysisData] = useState(null);
  const [atsReport, setAtsReport] = useState(null);
  const [suggestedProjects, setSuggestedProjects] = useState([]);
  const [resumeState, dispatchResume] = useReducer(resumeHistoryReducer, {
    past: [],
    present: null,
    future: []
  });
  const resumeData = resumeState.present;
  const resumeHistory = resumeState.past;
  const resumeFuture = resumeState.future;
  const initResumeData = useCallback((data) => dispatchResume({ type: "INIT", payload: data }), []);
  const setResumeDataWithHistory = useCallback((updater) => dispatchResume({ type: "COMMIT", payload: updater }), []);
  const [matchScore, setMatchScore] = useState(0);

  // AI Chatbox Copilot state (Multi-Page Resume + dedicated 1-Page Resume Copilot)
  const [chatMessages, setChatMessages] = useState([
    {
      id: "welcome",
      sender: "ai",
      text: "👋 Hi! I'm your AI Resume Copilot. After generating your resume, type any problem or upload / paste a screenshot (e.g. 'Add this certificate', 'Change projects to match this screenshot', 'Make summary more executive', 'Use this photo as my profile picture') and I will update your resume below in real time!",
      time: "Ready",
      changes: []
    }
  ]);
  const [chatInput, setChatInput] = useState("");
  const [chatAttachedImages, setChatAttachedImages] = useState([]);
  const [isChatDragging, setIsChatDragging] = useState(false);
  const [isChatSubmitting, setIsChatSubmitting] = useState(false);

  const [singlePageChatMessages, setSinglePageChatMessages] = useState([
    {
      id: "sp-welcome",
      sender: "ai",
      text: "👋 Hi! I'm your 1-Page Resume Copilot. Type any change or upload / paste (Ctrl+V) a screenshot (e.g. 'Ensure 3 points per internship', 'Make summary at least 3 lines', 'Add AWS certification', 'Sync all details from above resume') and I will update your 1-Page Resume below in real time!",
      time: "Ready",
      changes: []
    }
  ]);
  const [singlePageChatInput, setSinglePageChatInput] = useState("");
  const [singlePageChatAttachedImages, setSinglePageChatAttachedImages] = useState([]);
  const [isSinglePageChatDragging, setIsSinglePageChatDragging] = useState(false);
  const [isSinglePageChatSubmitting, setIsSinglePageChatSubmitting] = useState(false);

  const [lightboxImage, setLightboxImage] = useState(null);

  const formatFileSize = (bytes) => {
    if (!bytes) return "";
    if (bytes < 1024) return bytes + " B";
    if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + " KB";
    return (bytes / (1024 * 1024)).toFixed(1) + " MB";
  };

  const attachImagesToState = (files, setImages) => {
    if (!files || files.length === 0) return;
    Array.from(files).forEach((file) => {
      if (!file.type || !file.type.startsWith("image/")) return;
      const reader = new FileReader();
      reader.onload = (event) => {
        setImages((prev) => [
          ...prev,
          {
            id: Date.now() + "_" + Math.random().toString(36).substring(2, 9),
            dataUrl: event.target.result,
            name: file.name || "Screenshot",
            size: formatFileSize(file.size)
          }
        ]);
      };
      reader.readAsDataURL(file);
    });
  };

  const removeImageFromState = (idToRemove, setImages) => {
    setImages((prev) => prev.filter((img) => img.id !== idToRemove));
  };

  const createChatPasteHandler = (setImages) => (e) => {
    if (e.clipboardData && e.clipboardData.items) {
      const imgFiles = [];
      for (let i = 0; i < e.clipboardData.items.length; i++) {
        const item = e.clipboardData.items[i];
        if (item.type && item.type.startsWith("image/")) {
          const file = item.getAsFile();
          if (file) imgFiles.push(file);
        }
      }
      if (imgFiles.length > 0) {
        e.preventDefault();
        e.stopPropagation();
        attachImagesToState(imgFiles, setImages);
      }
    }
  };

  // Direct Project Photo upload & remove handlers

  const handleProjectPhotoUpload = (e, projectIndex) => {
    const file = e.target.files && e.target.files[0];

    if (file && file.type.startsWith("image/")) {
      const reader = new FileReader();

      reader.onload = (event) => {
        setResumeDataWithHistory((prev) => {
          if (!prev || !prev.projects) return prev;
          const newProjects = [...prev.projects];
          newProjects[projectIndex] = {
            ...newProjects[projectIndex],
            image: event.target.result
          };
          return { ...prev, projects: newProjects };
        });
      };

      reader.readAsDataURL(file);
    }
  };
  const handleRemoveProjectPhoto = (projectIndex) => {
    setResumeDataWithHistory((prev) => {
      if (!prev || !prev.projects) return prev;
      const newProjects = [...prev.projects];
      const updatedProj = { ...newProjects[projectIndex] };
      delete updatedProj.image;
      delete updatedProj.photo;
      newProjects[projectIndex] = updatedProj;
      return { ...prev, projects: newProjects };
    });
  };



  // Global Clipboard Paste (Ctrl+V) handler for Candidate Photo

  useEffect(() => {
    const handlePaste = (e) => {

      if (e.clipboardData && e.clipboardData.items) {

        for (let i = 0; i < e.clipboardData.items.length; i++) {
          const item = e.clipboardData.items[i];

          if (item.type.startsWith("image/")) {
            const blob = item.getAsFile();

            if (blob) {
              const reader = new FileReader();

              reader.onload = (event) => {

                setCandidatePhoto(event.target.result);

                setPhotoPasteNotice("✓ Image pasted from clipboard!");

                setTimeout(() => setPhotoPasteNotice(""), 3500);
              };

              reader.readAsDataURL(blob);
            }

            break;
          }
        }
      }
    };

    window.addEventListener("paste", handlePaste);
    return () => window.removeEventListener("paste", handlePaste);
  }, []);

  // Photo File Upload Handler

  const handlePhotoFileChange = (e) => {
    const file = e.target.files && e.target.files[0];

    if (file && file.type.startsWith("image/")) {
      const reader = new FileReader();

      reader.onload = (event) => {

        setCandidatePhoto(event.target.result);

        setPhotoPasteNotice("✓ Photo uploaded successfully!");

        setTimeout(() => setPhotoPasteNotice(""), 3500);
      };

      reader.readAsDataURL(file);
    }
  };

  // Download & Refresh states

  const [isDownloading, setIsDownloading] = useState(false);
  const [isDownloadingPdf, setIsDownloadingPdf] = useState(false);
  const [isRefreshing, setIsRefreshing] = useState(false);

  // Resume page measurement state & ref

  const resumeRef = useRef(null);
  const [estimatedPages, setEstimatedPages] = useState(1);
  const [pageBreaks, setPageBreaks] = useState([]);

  // Microsoft Word Direct Editing Mode state & handlers

  const [isWordMode, setIsWordMode] = useState(true);
  const [saveIndicator, setSaveIndicator] = useState("");
  const [resumeFont, setResumeFont] = useState("");

  // Shared layout & single-page preview states & refs
  const [isOnePageFit, setIsOnePageFit] = useState(false);
  const [documentFontDelta, setDocumentFontDelta] = useState(0);
  const [layoutVersion, setLayoutVersion] = useState(0);
  const [singlePageDensity, setSinglePageDensity] = useState("normal");
  const [singlePageWordMode, setSinglePageWordMode] = useState(true);
  const [singlePageSaveIndicator, setSinglePageSaveIndicator] = useState("");
  const [isSinglePageDownloading, setIsSinglePageDownloading] = useState(false);
  const [isSinglePageDownloadingPdf, setIsSinglePageDownloadingPdf] = useState(false);
  const [isSinglePageRefreshing, setIsSinglePageRefreshing] = useState(false);
  const [autoBalanceLayout, setAutoBalanceLayout] = useState(true);
  const [singlePageLayoutMetrics, setSinglePageLayoutMetrics] = useState({
    utilizationPct: 100, fitStatus: "balanced", overflowPx: 0
  });
  const singlePageResumeRef = useRef(null);
  const lastActiveResumeRef = useRef("multi"); // "multi" | "single"
  const savedSelectionsRef = useRef({ multi: null, single: null });

  useEffect(() => {
    const handleSelectionChange = () => {
      const sel = window.getSelection();
      if (!sel || sel.rangeCount === 0) {
        if (!document.activeElement?.closest?.(".word-format-banner")) {
          savedSelectionsRef.current = { multi: null, single: null };
        }
        return;
      }
      const range = sel.getRangeAt(0);
      const target = findResumeTargetForNode(
        range.commonAncestorContainer,
        resumeRef,
        singlePageResumeRef
      );
      if (!target) {
        if (range.collapsed && !document.activeElement?.closest?.(".word-format-banner")) {
          savedSelectionsRef.current = { multi: null, single: null };
        }
        return;
      }
      if (isRangeInsideContainer(range, target.container)) {
        savedSelectionsRef.current[target.mode] = range.cloneRange();
        lastActiveResumeRef.current = target.mode;
      } else if (range.collapsed) {
        savedSelectionsRef.current[target.mode] = null;
      }
    };
    document.addEventListener("selectionchange", handleSelectionChange);
    return () => document.removeEventListener("selectionchange", handleSelectionChange);
  }, []);

  const triggerSaveIndicator = useCallback((msg = "✓ Auto-Saved to Document") => {
    setSaveIndicator(msg);
    setTimeout(() => setSaveIndicator(""), 2500);
  }, []);

  const triggerSinglePageSaveIndicator = useCallback((msg = "✓ Auto-Saved to Document") => {
    setSinglePageSaveIndicator(msg);
    setTimeout(() => setSinglePageSaveIndicator(""), 2500);
  }, []);

  const notifyTargetBanner = useCallback((mode, msg) => {
    if (mode === "single") {
      triggerSinglePageSaveIndicator(msg);
    } else {
      triggerSaveIndicator(msg);
    }
  }, [triggerSaveIndicator, triggerSinglePageSaveIndicator]);

  const notifyAllBanners = useCallback((msg = "✓ Auto-Saved to Document") => {
    triggerSaveIndicator(msg);
    triggerSinglePageSaveIndicator(msg);
  }, [triggerSaveIndicator, triggerSinglePageSaveIndicator]);

  const undoResumeData = useCallback(() => {
    if (resumeHistory.length === 0) return;
    dispatchResume({ type: "UNDO" });
    notifyAllBanners("↶ Undone");
  }, [resumeHistory.length, notifyAllBanners]);

  const redoResumeData = useCallback(() => {
    if (resumeFuture.length === 0) return;
    dispatchResume({ type: "REDO" });
    notifyAllBanners("↷ Redone");
  }, [resumeFuture.length, notifyAllBanners]);

  // Global Ctrl+Z / Ctrl+Y / Ctrl+Shift+Z Undo/Redo when focus is not inside an editable text field
  useEffect(() => {
    const handleUndoRedoKeyDown = (e) => {
      if (!resumeData) return;
      const active = document.activeElement;
      if (
        active &&
        (active.isContentEditable ||
          active.tagName === "INPUT" ||
          active.tagName === "TEXTAREA" ||
          active.tagName === "SELECT")
      ) {
        return;
      }
      const mod = e.ctrlKey || e.metaKey;
      if (!mod) return;
      const key = e.key.toLowerCase();
      if (key === "z" && !e.shiftKey) {
        if (resumeHistory.length > 0) {
          e.preventDefault();
          undoResumeData();
        }
      } else if (key === "y" || (key === "z" && e.shiftKey)) {
        if (resumeFuture.length > 0) {
          e.preventDefault();
          redoResumeData();
        }
      }
    };
    window.addEventListener("keydown", handleUndoRedoKeyDown);
    return () => window.removeEventListener("keydown", handleUndoRedoKeyDown);
  }, [resumeData, resumeHistory.length, resumeFuture.length, undoResumeData, redoResumeData]);

  const recomputeAllLayouts = useCallback(() => {
    if (resumeRef.current) {
      try {
        const multiLayout = computeMultiPageLayout(resumeRef.current);
        setEstimatedPages(multiLayout.estimatedPages);
        setPageBreaks(multiLayout.pageBreaks);
      } catch (err) {
        console.warn("Multi-page layout fallback:", err);
      }
    }
    if (autoBalanceLayout && singlePageResumeRef.current && resumeData) {
      try {
        const metrics = computeSinglePageLayout(singlePageResumeRef.current, {
          targetHeight: 1123,
          fontSizeDelta: documentFontDelta
        });
        if (metrics) {
          setSinglePageLayoutMetrics(metrics);
        }
      } catch (err) {
        console.warn("Auto-balance layout safe fallback:", err);
      }
    }
  }, [autoBalanceLayout, resumeData, documentFontDelta]);

  // Refresh Resume (Single-Page toolbar): ONLY re-layouts resumeData, never regenerates from master resume
  const handleSinglePageRefresh = () => {
    if (!resumeData || isSinglePageRefreshing) return;
    setIsSinglePageRefreshing(true);
    setLayoutVersion((v) => v + 1);
    requestAnimationFrame(() => {
      recomputeAllLayouts();
      triggerSinglePageSaveIndicator("✓ Layout Refreshed!");
      setIsSinglePageRefreshing(false);
    });
  };

  const handleDownloadSinglePageDocx = async () => {
    if (!resumeData) return;
    setIsSinglePageDownloading(true);
    triggerSinglePageSaveIndicator("📥 Preparing Single-Page DOCX...");
    try {
      await document.fonts.ready;
      const paper = singlePageResumeRef.current;
      if (!paper) throw new Error("Resume preview is not available");
      const measure = (selector, property, fallback) => {
        const element = paper.querySelector(selector);
        return element ? parseFloat(getComputedStyle(element)[property]) || fallback : fallback;
      };
      const response = await fetch(`${API_BASE}/download-single-page-docx`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          tailored_content: {
            ...resumeData,
            ats_mode: true,
            include_photo: includePhotoInExport,
            photo: includePhotoInExport ? candidatePhoto : null,
            job_title: resumeData.job_title || analysisData?.job_title || "",
            font_family: resumeFont || "",
            preview_typography: {
              body_px: measure('.resume-summary-text, .resume-skill-row, .exp-bullets', 'fontSize', 10),
              name_px: measure('.candidate-name', 'fontSize', 15),
              heading_px: measure('.resume-sec-title', 'fontSize', 10.5),
              header_px: measure('.exp-role, .proj-name', 'fontSize', 10),
              bullet_px: measure('.exp-bullets, .proj-bullets', 'fontSize', 10),
              line_height: parseFloat(getComputedStyle(paper).getPropertyValue('--body-line-height')) || 1.25,
              section_gap_px: parseFloat(getComputedStyle(paper).getPropertyValue('--section-gap')) || 5
            }
          }
        })
      });
      if (!response.ok) throw new Error("Download failed");
      const blob = await response.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = buildAtsFilename(resumeData, analysisData, "docx");
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
      triggerSinglePageSaveIndicator("✓ Single-Page DOCX Downloaded!");
    } catch (err) {
      console.error("Single-page DOCX download error:", err);
      triggerSinglePageSaveIndicator("⚠️ DOCX download error");
    } finally {
      setIsSinglePageDownloading(false);
    }
  };

  const handleDownloadSinglePagePdf = async () => {
    if (!resumeData) return;
    setIsSinglePageDownloadingPdf(true);
    triggerSinglePageSaveIndicator("📄 Generating Text-Selectable ATS PDF...");
    try {
      const response = await fetch(`${API_BASE}/download-single-page-pdf`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          tailored_content: {
            ...resumeData,
            ats_mode: true,
            include_photo: includePhotoInExport,
            photo: includePhotoInExport ? candidatePhoto : null,
            job_title: resumeData.job_title || analysisData?.job_title || "",
            font_family: resumeFont || ""
          }
        })
      });
      if (!response.ok) throw new Error("PDF download failed");
      const blob = await response.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = buildAtsFilename(resumeData, analysisData, "pdf");
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
      triggerSinglePageSaveIndicator("✓ Single-Page PDF Downloaded!");
    } catch (err) {
      console.error("Single-page PDF download error:", err);
      triggerSinglePageSaveIndicator("⚠️ PDF download error");
    } finally {
      setIsSinglePageDownloadingPdf(false);
    }
  };

  // Auto-balance single-page layout when shared resumeData or layout settings change
  useEffect(() => {
    if (autoBalanceLayout && singlePageResumeRef.current && resumeData) {
      try {
        const metrics = computeSinglePageLayout(singlePageResumeRef.current, {
          targetHeight: 1123,
          fontSizeDelta: documentFontDelta
        });
        if (metrics) {
          setSinglePageLayoutMetrics(metrics);
        }
      } catch (err) {
        console.warn("Auto-balance layout safe fallback:", err);
      }
    }
  }, [resumeData, autoBalanceLayout, singlePageDensity, candidatePhoto, documentFontDelta, resumeFont, layoutVersion]);

  const handleSelectionSizeAdjust = (delta, preferredMode = null) => {
    const targetMode = preferredMode || lastActiveResumeRef.current;
    const resolved = resolveActiveResumeSelection({
      multiRef: resumeRef,
      singleRef: singlePageResumeRef,
      savedSelectionsRef,
      preferredMode: targetMode
    });

    if (resolved) {
      try {
        const result = applyFontSizeDeltaToRange(
          resolved.range,
          delta,
          resolved.container,
          resolved.selection
        );
        if (result) {
          if (result.nextRange) {
            savedSelectionsRef.current[resolved.mode] = result.nextRange.cloneRange();
          }
          setLayoutVersion((v) => v + 1);
          notifyTargetBanner(resolved.mode, `✓ Selected Text: ${result.metric}px`);
          return;
        }
      } catch (err) {
        console.warn("Selection size adjust fallback:", err);
      }
    }

    // Document-wide font size re-layout (never regenerates resumeData)
    setDocumentFontDelta((prev) => {
      const next = Math.max(-3, Math.min(5, Math.round((prev + delta * 0.5) * 10) / 10));
      return next;
    });
    setLayoutVersion((v) => v + 1);
    notifyTargetBanner(targetMode, delta > 0 ? "✓ Font Size Increased" : "✓ Font Size Decreased");
  };

  const handleSelectionFontChange = (fontFamily, preferredMode = null) => {
    const targetMode = preferredMode || lastActiveResumeRef.current;
    const resolved = resolveActiveResumeSelection({
      multiRef: resumeRef,
      singleRef: singlePageResumeRef,
      savedSelectionsRef,
      preferredMode: targetMode
    });

    if (resolved) {
      try {
        const result = applyFontFamilyToRange(
          resolved.range,
          fontFamily,
          resolved.container,
          resolved.selection
        );
        if (result) {
          if (result.nextRange) {
            savedSelectionsRef.current[resolved.mode] = result.nextRange.cloneRange();
          }
          setLayoutVersion((v) => v + 1);
          const fontName = fontFamily
            ? fontFamily.split(",")[0].replace(/['"]/g, "")
            : "Default";
          notifyTargetBanner(resolved.mode, `✓ Selected Font: ${fontName}`);
          return;
        }
      } catch (err) {
        console.warn("Font selection change error:", err);
      }
    }

    if (!fontFamily) {
      setResumeFont("");
      setLayoutVersion((v) => v + 1);
      notifyTargetBanner(targetMode, "✓ Document Font: Default");
      return;
    }

    setResumeFont(fontFamily);
    setLayoutVersion((v) => v + 1);
    const fontName = fontFamily.split(",")[0].replace(/['"]/g, "");
    notifyTargetBanner(targetMode, `✓ Document Font: ${fontName}`);
  };

  // Unified manual edit handlers — write back to shared resumeData + Undo/Redo history
  const updateField = (field, value) => {
    setResumeDataWithHistory((prev) => {
      if (!prev) return prev;
      return { ...prev, [field]: value };
    });
    notifyAllBanners();
  };

  const updateContactField = (field, value) => {
    setResumeDataWithHistory((prev) => {
      if (!prev) return prev;
      const contactObj = typeof prev.contact === "object" && prev.contact !== null ? { ...prev.contact } : {};
      contactObj[field] = value;
      return { ...prev, contact: contactObj };
    });
    notifyAllBanners("✓ Saved Contact Info");
  };

  const updateSkillCategory = (category, valueString, newCategory = null) => {
    setResumeDataWithHistory((prev) => {
      if (!prev) return prev;
      const tokens = typeof valueString === "string"
        ? valueString.split(",").map((s) => s.trim()).filter(Boolean)
        : valueString;
      const nextCatName = newCategory !== null ? String(newCategory).replace(/:\s*$/, "").trim() : category;
      if (Array.isArray(prev.skills)) {
        const nextSkills = prev.skills.map((entry) =>
          entry && typeof entry === "object" && entry.category === category
            ? {
                ...entry,
                category: nextCatName || entry.category,
                ...(valueString !== null ? { items: tokens } : {})
              }
            : entry
        );
        return { ...prev, skills: nextSkills };
      }
      const skillsObj = typeof prev.skills === "object" && prev.skills !== null ? { ...prev.skills } : {};
      if (newCategory !== null && nextCatName && nextCatName !== category) {
        const existingItems = skillsObj[category];
        delete skillsObj[category];
        skillsObj[nextCatName] = valueString !== null ? tokens : existingItems;
      } else if (valueString !== null) {
        skillsObj[category] = tokens;
      }
      return { ...prev, skills: skillsObj };
    });
    notifyAllBanners("✓ Saved Skills");
  };

  const updateExpField = (expIdx, field, value) => {
    setResumeDataWithHistory((prev) => {
      if (!prev || !prev.experience) return prev;
      const newExp = [...prev.experience];
      if (newExp[expIdx]) {
        const entry = { ...newExp[expIdx], [field]: value };
        if (field === "role" && "title" in entry) entry.title = value;
        if (field === "duration" && "dates" in entry) entry.dates = value;
        newExp[expIdx] = entry;
      }
      return { ...prev, experience: newExp };
    });
    notifyAllBanners("✓ Saved Experience");
  };

  const updateExpBullet = (expIdx, bIdx, value) => {
    setResumeDataWithHistory((prev) => {
      if (!prev || !prev.experience) return prev;
      const newExp = [...prev.experience];
      if (newExp[expIdx] && newExp[expIdx].bullets) {
        const newBullets = [...newExp[expIdx].bullets];
        newBullets[bIdx] = value;
        newExp[expIdx] = { ...newExp[expIdx], bullets: newBullets };
      }
      return { ...prev, experience: newExp };
    });
    notifyAllBanners("✓ Saved Experience Bullet");
  };

  const addExpBullet = (expIdx) => {
    setResumeDataWithHistory((prev) => {
      if (!prev || !prev.experience) return prev;
      const newExp = [...prev.experience];
      if (newExp[expIdx]) {
        const newBullets = [...(newExp[expIdx].bullets || []), "Engineered and optimized core backend systems, increasing operational throughput by 30%."];
        newExp[expIdx] = { ...newExp[expIdx], bullets: newBullets };
      }
      return { ...prev, experience: newExp };
    });
    notifyAllBanners("✓ Bullet Added");
  };

  const deleteExpBullet = (expIdx, bIdx) => {
    setResumeDataWithHistory((prev) => {
      if (!prev || !prev.experience) return prev;
      const newExp = [...prev.experience];
      if (newExp[expIdx] && newExp[expIdx].bullets) {
        const newBullets = newExp[expIdx].bullets.filter((_, i) => i !== bIdx);
        newExp[expIdx] = { ...newExp[expIdx], bullets: newBullets };
      }
      return { ...prev, experience: newExp };
    });
    notifyAllBanners("✓ Bullet Removed");
  };

  const updateProjField = (projIdx, field, value) => {
    setResumeDataWithHistory((prev) => {
      if (!prev || !prev.projects) return prev;
      const newProj = [...prev.projects];
      if (newProj[projIdx]) {
        const entry = { ...newProj[projIdx], [field]: value };
        if (field === "name" && "title" in entry) entry.title = value;
        newProj[projIdx] = entry;
      }
      return { ...prev, projects: newProj };
    });
    notifyAllBanners("✓ Saved Project");
  };

  const updateProjBullet = (projIdx, bIdx, value) => {
    setResumeDataWithHistory((prev) => {
      if (!prev || !prev.projects) return prev;
      const newProj = [...prev.projects];
      if (newProj[projIdx] && newProj[projIdx].bullets) {
        const newBullets = [...newProj[projIdx].bullets];
        newBullets[bIdx] = value;
        newProj[projIdx] = { ...newProj[projIdx], bullets: newBullets };
      }
      return { ...prev, projects: newProj };
    });
    notifyAllBanners("✓ Saved Project Bullet");
  };

  const addProjBullet = (projIdx) => {
    setResumeDataWithHistory((prev) => {
      if (!prev || !prev.projects) return prev;
      const newProj = [...prev.projects];
      if (newProj[projIdx]) {
        const newBullets = [...(newProj[projIdx].bullets || []), "Implemented scalable microservices and database queries, delivering 30% performance gain."];
        newProj[projIdx] = { ...newProj[projIdx], bullets: newBullets };
      }
      return { ...prev, projects: newProj };
    });
    notifyAllBanners("✓ Project Bullet Added");
  };

  const deleteProjBullet = (projIdx, bIdx) => {
    setResumeDataWithHistory((prev) => {
      if (!prev || !prev.projects) return prev;
      const newProj = [...prev.projects];
      if (newProj[projIdx] && newProj[projIdx].bullets) {
        const newBullets = newProj[projIdx].bullets.filter((_, i) => i !== bIdx);
        newProj[projIdx] = { ...newProj[projIdx], bullets: newBullets };
      }
      return { ...prev, projects: newProj };
    });
    notifyAllBanners("✓ Bullet Removed");
  };

  const updateEduField = (eduIdx, field, value) => {
    setResumeDataWithHistory((prev) => {
      if (!prev || !prev.education) return prev;
      const newEdu = [...prev.education];
      if (newEdu[eduIdx]) {
        if (typeof newEdu[eduIdx] === "object") {
          const entry = { ...newEdu[eduIdx], [field]: value };
          if (field === "year") {
            entry.duration = value;
          } else if (field === "institution" && value.includes("—")) {
            entry.location = "";
          } else if (field === "degree") {
            entry.score = "";
          }
          newEdu[eduIdx] = entry;
        } else {
          newEdu[eduIdx] = value;
        }
      }
      return { ...prev, education: newEdu };
    });
    notifyAllBanners("✓ Saved Education");
  };

  const updateCert = (certIdx, value) => {
    setResumeDataWithHistory((prev) => {
      if (!prev || !prev.certifications) return prev;
      const newCerts = [...prev.certifications];
      newCerts[certIdx] = value;
      return { ...prev, certifications: newCerts };
    });
    notifyAllBanners("✓ Saved Certification");
  };

  const addCert = () => {
    setResumeDataWithHistory((prev) => {
      if (!prev) return prev;
      const newCerts = [...(prev.certifications || []), "AWS Certified Solutions Architect - Associate"];
      return { ...prev, certifications: newCerts };
    });
    notifyAllBanners("✓ Certification Added");
  };

  const deleteCert = (certIdx) => {
    setResumeDataWithHistory((prev) => {
      if (!prev || !prev.certifications) return prev;
      const newCerts = prev.certifications.filter((_, idx) => idx !== certIdx);
      return { ...prev, certifications: newCerts };
    });
    notifyAllBanners("✓ Certification Removed");
  };

  useEffect(() => {
    if (resumeData) {
      const updatePageLayout = () => {
        if (!resumeRef.current) return;
        const multiLayout = computeMultiPageLayout(resumeRef.current);
        setEstimatedPages(multiLayout.estimatedPages);
        setPageBreaks(multiLayout.pageBreaks);
      };
      const timer = setTimeout(updatePageLayout, 150);
      window.addEventListener("resize", updatePageLayout);
      return () => {
        clearTimeout(timer);
        window.removeEventListener("resize", updatePageLayout);
      };
    }
  }, [resumeData, candidatePhoto, isOnePageFit, documentFontDelta, resumeFont, layoutVersion]);

  // Ollama health state

  const [health, setHealth] = useState({

    loading: true,

    ollama: false,

    model: "llama3.2:3b",

    model_found: false,

    error: null

  });
  const checkHealth = async () => {

    try {

      setHealth((prev) => ({ ...prev, loading: true }));
      const res = await fetch(`${API_BASE}/health`);

      if (res.ok) {
        const data = await res.json();

        setHealth({

          loading: false,

          ollama: data.ollama,

          provider: data.provider || "ollama",

          model: data.model || "Cloud AI",

          model_found: data.model_found,

          error: data.error

        });
      } else {

        setHealth({

          loading: false,

          ollama: false,

          provider: "offline",

          model: "AI Offline",

          model_found: false,

          error: "Backend responded with an error."

        });
      }
    } catch {

      setHealth({

        loading: false,

        ollama: false,

        provider: "offline",

        model: "AI Offline",

        model_found: false,

        error: "Cannot connect to backend server. Please verify your backend is running."

      });
    }
  };

  useEffect(() => {

    checkHealth();
  }, []);

  const handleMasterResumeFileSelect = async (file) => {
    if (!file) return;
    setResume(file);
    setErrorMessage("");
    setIsParsingMaster(true);
    try {
      const formData = new FormData();
      formData.append("resume", file);
      const res = await fetch(`${API_BASE}/parse-master-resume`, {
        method: "POST",
        body: formData
      });
      const data = await res.json();
      if (res.ok && data?.master_resume) {
        setMasterResume(data.master_resume);
        if (data.resume_text) {
          setExtractedResume(data.resume_text);
        }
        setIsProjectBankExpanded(true);
      }
    } catch (parseErr) {
      console.warn("Master resume pre-parse warning:", parseErr);
    } finally {
      setIsParsingMaster(false);
    }
  };

  const updateProjectBankItem = (index, field, value) => {
    setMasterResume((prev) => {
      if (!prev) return prev;
      const currentBank = Array.isArray(prev.project_bank) ? prev.project_bank : [];
      const nextBank = currentBank.map((item, idx) =>
        idx === index ? { ...item, [field]: value } : item
      );
      return { ...prev, project_bank: nextBank, projects: nextBank };
    });
  };

  const addProjectBankItem = () => {
    setMasterResume((prev) => {
      const base = prev || {
        name: "",
        contact: {},
        summary: "",
        skills: {},
        experience: [],
        education: [],
        certifications: [],
        project_bank: []
      };
      const currentBank = Array.isArray(base.project_bank) ? base.project_bank : [];
      const nextBank = [
        ...currentBank,
        {
          title: "New Project",
          stack: "",
          description: "",
          bullets: [""],
          link: ""
        }
      ];
      return { ...base, project_bank: nextBank, projects: nextBank };
    });
    setIsProjectBankExpanded(true);
  };

  const removeProjectBankItem = (index) => {
    setMasterResume((prev) => {
      if (!prev) return prev;
      const currentBank = Array.isArray(prev.project_bank) ? prev.project_bank : [];
      const nextBank = currentBank.filter((_, idx) => idx !== index);
      return { ...prev, project_bank: nextBank, projects: nextBank };
    });
  };

  const handleAddBuiltProject = (sp, spIdx) => {
    const bullets = Array.isArray(sp.bullets) ? sp.bullets : [];
    const newResumeProj = {
      name: sp.title || sp.name || "Built Project",
      technologies: sp.stack || sp.technologies || "",
      description: sp.description || "",
      bullets,
      link: sp.link || ""
    };
    setResumeDataWithHistory((prev) => {
      if (!prev) return prev;
      return {
        ...prev,
        projects: [...(prev.projects || []), newResumeProj]
      };
    });
    setMasterResume((prev) => {
      if (!prev) return prev;
      const bank = Array.isArray(prev.project_bank) ? prev.project_bank : [];
      const exists = bank.some(
        (b) => String(b.title || "").trim().toLowerCase() === String(newResumeProj.name).trim().toLowerCase()
      );
      if (exists) return prev;
      const nextBank = [
        ...bank,
        {
          title: newResumeProj.name,
          stack: newResumeProj.technologies,
          description: newResumeProj.description,
          bullets,
          link: newResumeProj.link
        }
      ];
      return { ...prev, project_bank: nextBank, projects: nextBank };
    });
    setSuggestedProjects((prev) => prev.filter((_, idx) => idx !== spIdx));
    setLayoutVersion((v) => v + 1);
    notifyAllBanners("✓ Added built project to resume");
  };

  const renderAtsReportSidebar = () => {
    const score = atsReport?.match_score ?? matchScore ?? 0;
    const matched = atsReport?.matched_keywords ?? analysisData?.matching_skills ?? [];
    const missing = atsReport?.missing_skills ?? analysisData?.missing_skills ?? [];
    const warnings = atsReport?.warnings ?? analysisData?.warnings ?? [];

    return (
      <aside className="ats-report-sidebar" aria-label="ATS Report">
        <div className="match-gauge-card ats-sidebar-gauge">
          <div className="gauge-circle">
            <span className="gauge-number">{score}%</span>
            <span className="gauge-label">ATS Score</span>
          </div>
          <p className="gauge-caption">ATS Report</p>
          <small className="ats-disclaimer">
            Live keyword &amp; gap match against Target JD.
          </small>
        </div>

        <div className="match-column">
          <div className="column-header matched-header">
            <span className="badge-icon">✓</span>
            <h4>Matched Keywords ({matched.length})</h4>
          </div>
          <div className="chip-group">
            {matched.length > 0 ? (
              matched.map((kw, idx) => (
                <span key={idx} className="chip chip-match">
                  ✓ {kw}
                </span>
              ))
            ) : (
              <span className="muted-text">None detected yet</span>
            )}
          </div>
        </div>

        <div className="match-column">
          <div className="column-header missing-header">
            <span className="badge-icon">!</span>
            <h4>Missing Keywords ({missing.length})</h4>
          </div>
          <div className="chip-group">
            {missing.length > 0 ? (
              missing.map((kw, idx) => (
                <span key={idx} className="chip chip-missing">
                  {kw}
                </span>
              ))
            ) : (
              <span className="muted-text">No missing JD keywords</span>
            )}
          </div>
        </div>

        {warnings.length > 0 && (
          <div className="match-column">
            <div className="column-header missing-header">
              <span className="badge-icon">!</span>
              <h4>Warnings ({warnings.length})</h4>
            </div>
            <ul className="changes-bullets-list" style={{ marginBottom: 0 }}>
              {warnings.map((w, idx) => (
                <li key={idx}>{w}</li>
              ))}
            </ul>
          </div>
        )}
      </aside>
    );
  };

  const renderSuggestedProjectsPanel = () => {
    if (!Array.isArray(suggestedProjects) || suggestedProjects.length === 0) return null;
    return (
      <div className="changelog-card suggested-projects-panel" style={{ marginTop: "20px" }}>
        <div className="card-top-header" style={{ justifyContent: "space-between", flexWrap: "wrap", gap: "8px" }}>
          <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
            <span className="card-icon">💡</span>
            <h4>Suggested Projects ({suggestedProjects.length})</h4>
          </div>
          <span className="chip chip-missing">Not on resume — build before adding</span>
        </div>
        <div className="transforms-list" style={{ marginTop: "10px" }}>
          {suggestedProjects.map((sp, spIdx) => (
            <div key={spIdx} className="project-transform-item">
              <div className="proj-title-row" style={{ justifyContent: "space-between", flexWrap: "wrap", gap: "8px" }}>
                <div>
                  <span className="proj-num">Idea #{spIdx + 1}</span>
                  <strong>{sp.title}</strong>
                </div>
                <button
                  type="button"
                  className="btn-word-toggle"
                  onClick={() => handleAddBuiltProject(sp, spIdx)}
                  title="Add this project into your resume once you have built it"
                >
                  I built this - add to resume
                </button>
              </div>
              {sp.stack && (
                <div className="migration-pill">
                  <span className="pill-to">{sp.stack}</span>
                </div>
              )}
              <div className="proj-details-box">
                {sp.description && <p className="proj-transform-desc">{sp.description}</p>}
                {Array.isArray(sp.bullets) && sp.bullets.length > 0 && (
                  <ul className="changes-bullets-list" style={{ marginTop: "6px" }}>
                    {sp.bullets.map((b, bIdx) => (
                      <li key={bIdx}>{b}</li>
                    ))}
                  </ul>
                )}
              </div>
            </div>
          ))}
        </div>
      </div>
    );
  };

  const handleGenerate = async () => {

    setErrorMessage("");

    if (jdMethod === "text" && !jdText.trim()) {

      setErrorMessage("Please paste the Job Description text.");
      return;
    }

    if (jdMethod === "link" && !jdLink.trim()) {

      setErrorMessage("Please enter the Job Description URL.");
      return;
    }

    if (!resume) {

      setErrorMessage("Please upload your Master Resume (.pdf or .docx).");
      return;
    }

    try {

      setAppState("uploading");

      setStatusMessage("Uploading Master Resume...");
      const formData = new FormData();

      formData.append("jd_method", jdMethod);

      if (jdMethod === "text") {

        formData.append("jd_text", jdText);
      } else {

        formData.append("jd_link", jdLink);
      }

      formData.append("resume", resume);

      setAppState("processing_jd");

      setStatusMessage("Parsing Job Description requirements...");
      const uploadRes = await fetch(`${API_BASE}/upload`, {

        method: "POST",

        body: formData

      });
      const uploadData = await uploadRes.json();

      if (!uploadRes.ok) {

        throw new Error(uploadData.detail || "Failed to process JD and Resume");
      }

      setAppState("extracting_resume");

      setStatusMessage("Master Resume text extracted. Initializing AI transformation...");
      const rawJd = uploadData.jd_text;
      const rawResume = uploadData.resume_text;

      setExtractedJd(rawJd);

      setExtractedResume(rawResume);

      const resolvedMaster = masterResume
        ? {
            ...(uploadData.master_resume || {}),
            ...masterResume,
            project_bank:
              Array.isArray(masterResume.project_bank)
                ? masterResume.project_bank
                : (uploadData.master_resume?.project_bank || [])
          }
        : (uploadData.master_resume || null);
      if (resolvedMaster) {
        setMasterResume(resolvedMaster);
      }

      setAppState("ai_analysis");

      setStatusMessage(

        "AI analyzing JD: Adapting projects to target tech & database, aligning certifications..."

      );
      const analyzeRes = await fetch(`${API_BASE}/analyze`, {

        method: "POST",

        headers: { "Content-Type": "application/json" },

        body: JSON.stringify({

          jd_text: rawJd,

          resume_text: rawResume,

          resume_filename: uploadData.resume_filename || (resume ? resume.name : ""),

          ...(resolvedMaster ? { master_resume: resolvedMaster } : {})
        })
      });
      const analyzeData = await analyzeRes.json();

      if (!analyzeRes.ok) {

        throw new Error(analyzeData.detail || "AI analysis failed.");
      }

      setAppState("generating");

      setStatusMessage("Finalizing tailored resume format...");
      const rawTailored = { ...(analyzeData.resume || analyzeData.tailored_content || {}) };
      const parsedReport = analyzeData.ats_report || null;
      const finalTailored = enforceLocks(
        rawTailored,
        resolvedMaster || rawTailored.locked_fields
      );

      if (!finalTailored.ats_mode) {
        if (candidatePhoto) {
          finalTailored.photo = candidatePhoto;
        }
        if (additionalPhotos.length > 0 && finalTailored.projects) {
          additionalPhotos.forEach((ap, idx) => {
            if (idx < finalTailored.projects.length && !finalTailored.projects[idx].image) {
              finalTailored.projects[idx].image = ap.dataUrl;
            }
          });
        }
      }

      const normalizedReport = parsedReport || {
        match_score: analyzeData.match_score ?? 50,
        matched_keywords: analyzeData.analysis?.matching_skills || [],
        missing_skills: analyzeData.analysis?.missing_skills || [],
        warnings: analyzeData.analysis?.warnings || []
      };
      setAtsReport(normalizedReport);

      const mergedAnalysis = {
        ...(analyzeData.analysis || {}),
        matching_skills: normalizedReport.matched_keywords || analyzeData.analysis?.matching_skills || [],
        missing_skills: normalizedReport.missing_skills || analyzeData.analysis?.missing_skills || [],
        warnings: normalizedReport.warnings || analyzeData.analysis?.warnings || []
      };

      setAnalysisData(mergedAnalysis);
      setSuggestedProjects(
        Array.isArray(analyzeData.suggested_projects)
          ? analyzeData.suggested_projects
          : Array.isArray(analyzeData.analysis?.suggested_projects)
          ? analyzeData.analysis.suggested_projects
          : []
      );
      setIsOnePageFit(false);
      setDocumentFontDelta(0);
      initResumeData(finalTailored);

      setMatchScore(normalizedReport.match_score ?? analyzeData.match_score ?? 50);

      setAppState("completed");

      setStatusMessage("Tailored Resume ready!");
      const roleTitle = analyzeData.analysis?.job_title || "Target Role";

      const genTime = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
      setChatMessages((prev) => [
        ...prev,
        {
          id: Date.now(),
          sender: "ai",
          text: `🎉 Your tailored resume for "${roleTitle}" is ready! All projects are adapted to the target stack & database, industry certifications aligned, and keywords integrated. You can type in the box below to modify any part!`,
          time: genTime
        }
      ]);
      setSinglePageChatMessages((prev) => [
        ...prev,
        {
          id: Date.now() + 2,
          sender: "ai",
          text: `🎉 Your 1-Page Resume for "${roleTitle}" is ready! You can type in the box below or paste screenshots to tailor your resume in real time!`,
          time: genTime
        }
      ]);
    } catch (err) {

      console.error(err);

      setAppState("error");

      setErrorMessage(err.message || "An unexpected error occurred.");
    }
  };

  // Refresh Resume (Multi-Page toolbar): ONLY re-layouts resumeData, never regenerates from master resume
  const handleRefreshResume = () => {
    if (!resumeData || isRefreshing) return;
    setIsRefreshing(true);
    setLayoutVersion((v) => v + 1);
    requestAnimationFrame(() => {
      recomputeAllLayouts();
      triggerSaveIndicator("✓ Layout Refreshed!");
      setIsRefreshing(false);
    });
  };

  // Shared helper for Copilot Chat submission (Multi-Page and Single-Page share one resumeData)
  const executeCopilotChatRequest = async ({
    queryText,
    inputValue,
    setInputValue,
    attachedImagesList,
    setAttachedImagesList,
    isSubmittingState,
    setIsSubmittingState,
    setMessagesState,
    mode,
    emptyNotice,
    successText
  }) => {
    const query = (queryText || inputValue).trim();
    const imagesToSend = [...attachedImagesList];

    if ((!query && imagesToSend.length === 0) || isSubmittingState) return;
    const timeStr = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    const userMsg = {
      id: Date.now(),
      sender: "user",
      text: query || (imagesToSend.length > 0 ? `📷 Attached ${imagesToSend.length} photo(s) for resume update` : ""),
      images: imagesToSend.map((img) => img.dataUrl),
      imagesMeta: imagesToSend,
      time: timeStr
    };

    setMessagesState((prev) => [...prev, userMsg]);
    setInputValue("");
    setAttachedImagesList([]);

    if (!resumeData) {
      setTimeout(() => {
        setMessagesState((prev) => [
          ...prev,
          {
            id: Date.now() + 1,
            sender: "ai",
            text: emptyNotice,
            time: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
            isNotice: true
          }
        ]);
      }, 300);
      return;
    }

    setIsSubmittingState(true);

    try {
      const currentResumePayload = {
        ...resumeData,
        ...(candidatePhoto ? { photo: candidatePhoto } : {})
      };
      const res = await fetch(`${API_BASE}/copilot-chat`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          currentResume: currentResumePayload,
          mode,
          userInstruction: query,
          master_resume: masterResume || undefined,
          image_data: imagesToSend[0]?.dataUrl || null,
          images_data: imagesToSend.map((img) => img.dataUrl),
          jd_text: extractedJd
        })
      });

      let data = null;
      try {
        data = await res.json();
      } catch {
        throw new Error("The AI service returned an unreadable response. Please try again.");
      }

      if (!res.ok) {
        throw new Error(data?.detail || "Could not apply your instruction. Please try again.");
      }

      const rawUpdated = data?.updated_resume || data?.updated_content;
      const sectionErr = validateResumeSections(resumeData, rawUpdated);
      if (sectionErr) {
        throw new Error(`Invalid resume update from AI (${sectionErr}). Your current resume was kept unchanged.`);
      }

      const updated = enforceLocks(
        rawUpdated,
        masterResume || resumeData?.locked_fields,
        query
      );

      if (updated.photo) {
        setCandidatePhoto(updated.photo);
      } else if (query.toLowerCase().includes("remove photo")) {
        setCandidatePhoto(null);
      } else if (candidatePhoto) {
        updated.photo = candidatePhoto;
      }

      setResumeDataWithHistory(updated);
      setLayoutVersion((v) => v + 1);
      notifyAllBanners("✓ Updated via AI Copilot");

      const appliedChanges = Array.isArray(data.changes) && data.changes.length > 0
        ? data.changes
        : [`Updated resume according to: "${query || "attached image(s)"}"`];

      setMessagesState((prev) => [
        ...prev,
        {
          id: Date.now() + 1,
          sender: "ai",
          text: data.assistant_message || successText,
          changes: appliedChanges,
          extractedText: data.image_extracted_text || null,
          time: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })
        }
      ]);
    } catch (err) {
      console.error("Copilot chat error:", err);
      setMessagesState((prev) => [
        ...prev,
        {
          id: Date.now() + 1,
          sender: "ai",
          text: err.message || "Something went wrong while updating the resume. Please try again.",
          isError: true,
          time: new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })
        }
      ]);
    } finally {
      setIsSubmittingState(false);
    }
  };

  // Multi-Page Copilot Chat Submit
  const handleChatSubmit = (queryText) =>
    executeCopilotChatRequest({
      queryText,
      inputValue: chatInput,
      setInputValue: setChatInput,
      attachedImagesList: chatAttachedImages,
      setAttachedImagesList: setChatAttachedImages,
      isSubmittingState: isChatSubmitting,
      setIsSubmittingState: setIsChatSubmitting,
      setMessagesState: setChatMessages,
      mode: "multi",
      emptyNotice:
        "Please generate your initial tailored resume above first. Then whatever problem you type or screenshot you upload/paste here will directly update your resume in real time!",
      successText: "✓ Resume updated successfully!"
    });

  // 1-Page Resume Copilot Chat Submit
  const handleSinglePageChatSubmit = (queryText) =>
    executeCopilotChatRequest({
      queryText,
      inputValue: singlePageChatInput,
      setInputValue: setSinglePageChatInput,
      attachedImagesList: singlePageChatAttachedImages,
      setAttachedImagesList: setSinglePageChatAttachedImages,
      isSubmittingState: isSinglePageChatSubmitting,
      setIsSubmittingState: setIsSinglePageChatSubmitting,
      setMessagesState: setSinglePageChatMessages,
      mode: "single",
      emptyNotice:
        "Please generate your resume first. Then whatever problem you type or screenshot you upload/paste here will directly update your resume in real time!",
      successText: "✓ Resume updated successfully!"
    });

  // Toggle 1-Page Fit mode for Tailored Resume (Section 02): ONLY re-layouts resumeData
  const handleToggleTailoredSinglePage = () => {
    if (!resumeData) return;
    setIsOnePageFit((prev) => {
      const next = !prev;
      setLayoutVersion((v) => v + 1);
      triggerSaveIndicator(next ? "✓ 1-Page Fit: ON (Layout Only)" : "Switched to Multi-Page View");
      return next;
    });
  };
  const handleDownload = async () => {

    if (!resumeData) return;

    setIsDownloading(true);

    try {
      const payload = {
        ...resumeData,
        ats_mode: true,
        include_photo: includePhotoInExport,
        photo: includePhotoInExport ? candidatePhoto : null,
        job_title: resumeData.job_title || analysisData?.job_title || "",
        font_family: resumeFont || "",
        single_page: isOnePageFit,
        compact_layout: isOnePageFit
      };
      const res = await fetch(`${API_BASE}/download-docx`, {

        method: "POST",

        headers: { "Content-Type": "application/json" },

        body: JSON.stringify({

          tailored_content: payload

        })
      });

      if (!res.ok) {
        const errorData = await res.json();

        throw new Error(errorData.detail || "Download failed.");
      }
      const blob = await res.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement("a");

      a.href = url;
      a.download = buildAtsFilename(resumeData, analysisData, "docx");

      document.body.appendChild(a);

      a.click();

      window.URL.revokeObjectURL(url);

      document.body.removeChild(a);
    } catch (err) {

      alert(`Download failed: ${err.message}`);
    } finally {

      setIsDownloading(false);
    }
  };
  const handleDownloadPdf = async () => {

    if (!resumeData) return;

    setIsDownloadingPdf(true);

    try {
      const payload = {
        ...resumeData,
        ats_mode: true,
        include_photo: includePhotoInExport,
        photo: includePhotoInExport ? candidatePhoto : null,
        job_title: resumeData.job_title || analysisData?.job_title || "",
        font_family: resumeFont || "",
        single_page: isOnePageFit,
        compact_layout: isOnePageFit
      };
      const res = await fetch(`${API_BASE}/download-pdf`, {

        method: "POST",

        headers: { "Content-Type": "application/json" },

        body: JSON.stringify({

          tailored_content: payload

        })
      });

      if (!res.ok) {
        const errorData = await res.json();

        throw new Error(errorData.detail || "PDF download failed.");
      }
      const blob = await res.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement("a");

      a.href = url;
      a.download = buildAtsFilename(resumeData, analysisData, "pdf");

      document.body.appendChild(a);

      a.click();

      window.URL.revokeObjectURL(url);

      document.body.removeChild(a);
    } catch (err) {

      alert(`PDF download failed: ${err.message}`);
    } finally {

      setIsDownloadingPdf(false);
    }
  };
  const isProcessing = [

    "uploading",

    "processing_jd",

    "extracting_resume",

    "ai_analysis",

    "generating"

  ].includes(appState);
  return (
    <div className="app-root">
      {/* Header */}
      <header className="app-header">
        <div className="header-content">
          <div className="logo-section">
            <span className="logo-icon">✨</span>
            <div>
              <h1 className="app-title">AI Resume Tailor</h1>
              <p className="app-subtitle">

                Production-Ready Tech Stack Adaptation, Certification Aligner & ATS Optimizer

              </p>
            </div>
          </div>
          <div className="header-meta">
            <div className="model-badge">
              <span

                className={`status-dot ${

                  health.ollama && health.model_found ? "online" : "offline"

                }`}

              />
              <span className="model-name">
                {health.loading

                  ? "Checking AI status..."

                  : health.ollama

                  ? `${health.provider === "groq" ? "Cloud AI" : "AI"}: ${health.model}`

                  : "AI Backend Offline"}
              </span>
            </div>
            <span className="secure-badge">
              {health.provider === "groq" ? "⚡ Cloud AI Powered" : "🔒 Private & Secure"}
            </span>
          </div>
        </div>
      </header>
      {/* Warning banner if AI backend is offline */}
      {!health.loading && (!health.ollama || !health.model_found) && (
        <div className="warning-banner">
          <div className="warning-content">
            <span className="warning-icon">⚠️</span>
            <div>
              <strong>Backend Service Disconnected</strong>
              <p>
                {health.error || "Cannot connect to backend API."}{" "}

                If running on Vercel, make sure <code>VITE_API_BASE_URL</code> is set to your Render URL.

              </p>
            </div>
          </div>
          <button className="recheck-btn" onClick={checkHealth}>

            Check Again

          </button>
        </div>
      )}
      <main className="container">
        {/* Step 1: Input Panel */}
        <div className="input-grid">
          {/* Job Description Card */}
          <div className="upload-card jd-card">
            <div className="card-header">
              <span className="card-step">1</span>
              <h2>Job Description</h2>
            </div>
            <p className="card-desc">

              Paste the target job description or provide the posting URL.

            </p>
            {/* JD Tabs */}
            <div className="jd-tabs">
              <button

                className={`tab-button ${jdMethod === "text" ? "active" : ""}`}

                onClick={() => {

                  setJdMethod("text");

                  setErrorMessage("");
                }}

                disabled={isProcessing}

              >

                Paste JD

              </button>
              <button

                className={`tab-button ${jdMethod === "link" ? "active" : ""}`}

                onClick={() => {

                  setJdMethod("link");

                  setErrorMessage("");
                }}

                disabled={isProcessing}

              >

                JD Link

              </button>
            </div>
            {/* Paste JD Text */}
            {jdMethod === "text" && (
              <div className="jd-input-section">
                <label htmlFor="jd-textarea">Target Job Description</label>
                <textarea

                  id="jd-textarea"

                  className="jd-textarea"

                  placeholder="Paste the job description (roles, responsibilities, required languages, databases, certifications)..."

                  value={jdText}

                  onChange={(e) => setJdText(e.target.value)}

                  disabled={isProcessing}

                />
                <div className="character-count">{jdText.length} characters</div>
              </div>
            )}
            {/* JD Link Input */}
            {jdMethod === "link" && (
              <div className="jd-input-section">
                <label htmlFor="jd-link-input">Job Posting URL</label>
                <input

                  id="jd-link-input"

                  type="url"

                  className="jd-link-input"

                  placeholder="https://jobs.example.com/posting/12345"

                  value={jdLink}

                  onChange={(e) => setJdLink(e.target.value)}

                  disabled={isProcessing}

                />
                <small>Webpage text will be extracted automatically.</small>
              </div>
            )}
          </div>
          {/* Master Resume & Photo Card */}
          <div className="upload-card resume-card">
            <div className="card-header">
              <span className="card-step">2</span>
              <h2>Master Resume & Photo</h2>
            </div>
            <p className="card-desc">

              Upload your Master Resume document and optional candidate photo.

            </p>
            {/* Resume File Dropzone */}
            <div className="file-dropzone">
              <input

                id="resume-file-input"

                type="file"

                accept=".pdf,.docx"

                onChange={(e) => {
                  if (e.target.files && e.target.files[0]) {
                    handleMasterResumeFileSelect(e.target.files[0]);
                  }
                }}

                disabled={isProcessing}

              />
              <div className="file-info-box">
                {resume ? (
                  <div className="file-selected">
                    <span className="file-icon">📄</span>
                    <div className="file-details">
                      <span className="file-name">{resume.name}</span>
                      <span className="file-size">
                        {(resume.size / 1024).toFixed(1)} KB

                      </span>
                    </div>
                  </div>
                ) : (
                  <div className="file-empty">
                    <span className="file-icon">📁</span>
                    <p>Select PDF or DOCX Resume</p>
                  </div>
                )}
              </div>
            </div>
            {/* Candidate & Multiple Photos Uploader */}
            <div className="photo-upload-container">
              <div className="photo-header-row">
                <span className="photo-badge-icon">📷</span>
                <div>
                  <strong>Candidate & Project Photos (Multiple Photos Supported)</strong>
                  <p className="photo-hint-text">

                    Add candidate photo and screenshots for projects • Upload files or press <strong>Ctrl+V</strong> to paste from clipboard

                  </p>
                </div>
              </div>
              {photoPasteNotice && (
                <div className="photo-notice-tag">{photoPasteNotice}</div>
              )}
              {/* Profile Photo */}
              <div className="photo-subheading-label">Candidate Profile Photo</div>
              {candidatePhoto ? (
                <div className="photo-attached-card">
                  <img

                    src={candidatePhoto}

                    alt="Candidate Thumbnail"

                    className="photo-thumb-img"

                  />
                  <div className="photo-meta-info">
                    <span className="photo-status-text">✓ Profile photo set</span>
                    <div className="photo-btn-row">
                      <label className="photo-action-btn replace-btn">
                        <span>Change Photo</span>
                        <input

                          type="file"

                          accept="image/*"

                          onChange={handlePhotoFileChange}

                          style={{ display: "none" }}

                        />
                      </label>
                      <button

                        type="button"

                        className="photo-action-btn remove-btn"

                        onClick={() => setCandidatePhoto(null)}

                      >

                        Remove

                      </button>
                    </div>
                  </div>
                </div>
              ) : (
                <label className="photo-dropzone-box">
                  <input

                    type="file"

                    accept="image/*"

                    onChange={handlePhotoFileChange}

                    style={{ display: "none" }}

                  />
                  <div className="photo-empty-content">
                    <span className="photo-box-icon">🖼️</span>
                    <span className="photo-cta-text">

                      Choose profile photo or <strong>press Ctrl+V</strong> to paste

                    </span>
                    <span className="photo-format-hint">PNG, JPG, WebP</span>
                  </div>
                </label>
              )}
              {/* Additional Project Photos */}
              <div className="additional-photos-block">
                <div className="additional-photos-header">
                  <span>🖼️ Project Screenshots / Proofs ({additionalPhotos.length})</span>
                  <label className="photo-add-multi-btn">
                    <span>+ Add Project Photos</span>
                    <input

                      type="file"

                      accept="image/*"

                      multiple

                      onChange={(e) => {

                        if (e.target.files) {

                          Array.from(e.target.files).forEach((f) => {

                            if (f.type && f.type.startsWith("image/")) {
                              const r = new FileReader();

                              r.onload = (ev) => {

                                setAdditionalPhotos((prev) => [

                                  ...prev,
                                  { id: Date.now() + Math.random(), dataUrl: ev.target.result, name: f.name }
                                ]);
                              };

                              r.readAsDataURL(f);
                            }
                          });

                          e.target.value = "";
                        }
                      }}

                      style={{ display: "none" }}

                    />
                  </label>
                </div>
                {additionalPhotos.length > 0 && (
                  <div className="additional-photos-grid">
                    {additionalPhotos.map((ap) => (
                      <div key={ap.id} className="additional-photo-card">
                        <img

                          src={ap.dataUrl}

                          alt={ap.name}

                          className="additional-photo-thumb"

                          onClick={() => setLightboxImage(ap.dataUrl)}

                          title="Click to zoom image"

                        />
                        <button

                          type="button"

                          className="additional-photo-del"

                          onClick={() => setAdditionalPhotos((prev) => prev.filter((p) => p.id !== ap.id))}

                          title="Remove this photo"

                        >

                          ✕

                        </button>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
            {/* Editable Project Bank (parsed from Master Resume) */}
            <div className="project-bank-container">
              <div className="project-bank-header">
                <div>
                  <strong>
                    🗂️ Project Bank ({Array.isArray(masterResume?.project_bank) ? masterResume.project_bank.length : 0})
                  </strong>
                  <p className="photo-hint-text">
                    {isParsingMaster
                      ? "Parsing projects from your Master Resume..."
                      : "Edit title, stack, description, bullets, or link before tailoring."}
                  </p>
                </div>
                <div style={{ display: "flex", gap: "6px", alignItems: "center" }}>
                  <button
                    type="button"
                    className="photo-action-btn replace-btn"
                    onClick={addProjectBankItem}
                    disabled={isProcessing}
                  >
                    + Add Project
                  </button>
                  {(masterResume?.project_bank?.length || 0) > 0 && (
                    <button
                      type="button"
                      className="photo-action-btn"
                      onClick={() => setIsProjectBankExpanded((v) => !v)}
                    >
                      {isProjectBankExpanded ? "Hide" : "Edit"}
                    </button>
                  )}
                </div>
              </div>

              {isProjectBankExpanded && Array.isArray(masterResume?.project_bank) && masterResume.project_bank.length > 0 && (
                <div className="project-bank-list">
                  {masterResume.project_bank.map((proj, idx) => (
                    <div key={idx} className="project-bank-item">
                      <div className="project-bank-item-top">
                        <span className="proj-num">#{idx + 1}</span>
                        <input
                          type="text"
                          className="pb-input pb-title-input"
                          placeholder="Project Title"
                          value={proj.title || ""}
                          onChange={(e) => updateProjectBankItem(idx, "title", e.target.value)}
                          disabled={isProcessing}
                        />
                        <button
                          type="button"
                          className="photo-action-btn remove-btn"
                          onClick={() => removeProjectBankItem(idx)}
                          disabled={isProcessing}
                          title="Remove project from Project Bank"
                        >
                          Remove
                        </button>
                      </div>
                      <div className="project-bank-row-two">
                        <input
                          type="text"
                          className="pb-input"
                          placeholder="Tech Stack (e.g. Python, FastAPI, PostgreSQL)"
                          value={proj.stack || ""}
                          onChange={(e) => updateProjectBankItem(idx, "stack", e.target.value)}
                          disabled={isProcessing}
                        />
                        <input
                          type="text"
                          className="pb-input"
                          placeholder="Link (e.g. https://github.com/...)"
                          value={proj.link || ""}
                          onChange={(e) => updateProjectBankItem(idx, "link", e.target.value)}
                          disabled={isProcessing}
                        />
                      </div>
                      <input
                        type="text"
                        className="pb-input"
                        placeholder="Short Description"
                        value={proj.description || ""}
                        onChange={(e) => updateProjectBankItem(idx, "description", e.target.value)}
                        disabled={isProcessing}
                      />
                      <textarea
                        className="pb-textarea"
                        rows={2}
                        placeholder="Bullets (one bullet per line)"
                        value={Array.isArray(proj.bullets) ? proj.bullets.join("\n") : ""}
                        onChange={(e) =>
                          updateProjectBankItem(
                            idx,
                            "bullets",
                            e.target.value.split("\n")
                          )
                        }
                        disabled={isProcessing}
                      />
                    </div>
                  ))}
                </div>
              )}
            </div>
            <div className="resume-notice">
              <small>

                ✓ Supports PDF & DOCX • Real-life project transformation • Photo integration

              </small>
            </div>
          </div>
        </div>
        {/* Generate Button & Progress State */}
        <div className="action-area">
          <button

            className={`generate-button ${isProcessing ? "processing" : ""}`}

            onClick={handleGenerate}

            disabled={isProcessing}

          >
            {isProcessing ? (
              <span className="btn-spinner-content">
                <span className="spinner" />
                {statusMessage}
              </span>
            ) : appState === "completed" ? (

              "Regenerate Tailored Resume"

            ) : (

              "Generate Tailored Resume"

            )}
          </button>
          {/* Stepper Progress bar when processing */}
          {isProcessing && (
            <div className="progress-stepper">
              <div

                className={`step-item ${

                  [

                    "uploading",

                    "processing_jd",

                    "extracting_resume",

                    "ai_analysis",

                    "generating"

                  ].includes(appState)

                    ? "active"

                    : ""

                }`}

              >

                1. Upload

              </div>
              <div

                className={`step-item ${

                  [

                    "processing_jd",

                    "extracting_resume",

                    "ai_analysis",

                    "generating"

                  ].includes(appState)

                    ? "active"

                    : ""

                }`}

              >

                2. Parse JD

              </div>
              <div

                className={`step-item ${

                  [

                    "extracting_resume",

                    "ai_analysis",

                    "generating"

                  ].includes(appState)

                    ? "active"

                    : ""

                }`}

              >

                3. Extract Resume

              </div>
              <div

                className={`step-item ${

                  ["ai_analysis", "generating"].includes(appState)

                    ? "active"

                    : ""

                }`}

              >

                4. Adapt Projects & Databases

              </div>
              <div

                className={`step-item ${

                  appState === "generating" ? "active" : ""

                }`}

              >

                5. Align Certifications

              </div>
            </div>
          )}
          {/* Error Message */}
          {errorMessage && (
            <div className="error-banner">
              <span className="error-icon">✕</span>
              <span>{errorMessage}</span>
            </div>
          )}
        </div>
        {/* ======================================================== */}
        {/* RESULTS DASHBOARD (Visible when appState === 'completed') */}
        {/* ======================================================== */}
        {appState === "completed" && analysisData && resumeData && (
          <div className="results-dashboard">
            {/* Top Toolbar: Quick Download & Summary */}
            <div className="results-header-bar">
              <div>
                <h2 className="dashboard-title">Tailoring Results & Analysis</h2>
                <p className="dashboard-subtitle">

                  Tailored specifically for:{" "}
                  <strong>{analysisData.job_title || "Target Role"}</strong>
                </p>
              </div>
              <div className="header-download-group">
                <button

                  className="download-top-btn"

                  onClick={handleDownload}

                  disabled={isDownloading}

                  title="Download in Microsoft Word (.docx) format"

                >
                  {isDownloading ? "Generating DOCX..." : "📥 Word (.docx)"}
                </button>
                <button

                  className="download-top-btn download-top-pdf-btn"

                  onClick={handleDownloadPdf}

                  disabled={isDownloadingPdf}

                  title="Download in ATS-Friendly PDF format"

                >
                  {isDownloadingPdf ? "Generating PDF..." : "📄 PDF (.pdf)"}
                </button>
              </div>
            </div>
            {/* SECTION 1: JOB ANALYSIS */}
            <section className="dashboard-section job-analysis-section">
              <div className="section-title-wrap">
                <span className="section-num">01</span>
                <h3>Target Job Analysis</h3>
              </div>
              <div className="job-analysis-grid">
                <div className="info-block">
                  <h4>Target Role Title</h4>
                  <p className="job-title-tag">
                    {analysisData.job_title || "Target Position"}
                  </p>
                </div>
                <div className="info-block">
                  <h4>Target Tech Stack & Frameworks</h4>
                  <div className="chip-group">
                    {analysisData.target_tech_stack?.length > 0 ? (

                      analysisData.target_tech_stack.map((tech, idx) => (
                        <span key={idx} className="chip chip-req">

                          ⚡ {tech}
                        </span>
                      ))
                    ) : (
                      <span className="muted-text">None specified</span>
                    )}
                  </div>
                </div>
                <div className="info-block">
                  <h4>Target Database(s)</h4>
                  <div className="chip-group">
                    {analysisData.target_database?.length > 0 ? (

                      analysisData.target_database.map((db, idx) => (
                        <span key={idx} className="chip chip-db">

                          🗄️ {db}
                        </span>
                      ))
                    ) : (
                      <span className="muted-text">PostgreSQL, Redis</span>
                    )}
                  </div>
                </div>
                <div className="info-block">
                  <h4>Recommended Industry Certifications</h4>
                  <div className="chip-group">
                    {analysisData.certifications_recommended?.length > 0 ? (

                      analysisData.certifications_recommended.map((c, idx) => (
                        <span key={idx} className="chip chip-cert">

                          📜 {c}
                        </span>
                      ))
                    ) : (
                      <span className="muted-text">Cloud & Tech Certifications</span>
                    )}
                  </div>
                </div>
                <div className="info-block full-width">
                  <h4>Crucial ATS Keywords Extracted</h4>
                  <div className="chip-group">
                    {(analysisData.important_keywords || analysisData.keywords)?.map(

                      (kw, idx) => (
                        <span key={idx} className="chip chip-kw">

                          #{kw}
                        </span>
                      )
                    )}
                  </div>
                </div>
              </div>
            </section>
            {/* SECTION 4: AI CHATBOX COPILOT (MULTI-PAGE RESUME) */}
            <ResumeCopilotChat
              title="AI Resume Copilot Chat"
              subtitle="Type your problem, upload, or paste (Ctrl+V) any screenshot / photo like ChatGPT — the AI extracts the details and updates the resume below in real time!"
              statusLabel="Live Resume Synced"
              messages={chatMessages}
              input={chatInput}
              onInputChange={setChatInput}
              attachedImages={chatAttachedImages}
              onClearImages={() => setChatAttachedImages([])}
              onAttachImages={(files) => attachImagesToState(files, setChatAttachedImages)}
              onRemoveImage={(id) => removeImageFromState(id, setChatAttachedImages)}
              onPaste={createChatPasteHandler(setChatAttachedImages)}
              isDragging={isChatDragging}
              onDragStateChange={setIsChatDragging}
              isSubmitting={isChatSubmitting}
              suggestions={QUICK_PROMPTS}
              onSubmit={handleChatSubmit}
              onZoomImage={setLightboxImage}
              submitLabel="Update Resume"
            />
            {/* SECTION 2: AI TAILORED RESUME PREVIEW — MULTI-PAGE RESUME */}
            <section className="dashboard-section resume-preview-section">
              <div className="section-title-wrap resume-preview-header-wrap">
                <div className="section-title-left">
                  <span className="section-num">02</span>
                  <div style={{ display: "flex", alignItems: "center", gap: "10px", flexWrap: "wrap" }}>
                    <h3 style={{ margin: 0 }}>AI Tailored Resume Preview — Multi-Page Resume</h3>
                    <span className="mode-badge-pill" style={{ background: "#eff6ff", color: "#1d4ed8", borderColor: "#bfdbfe" }}>
                      📄 MULTI-PAGE
                    </span>
                  </div>
                </div>
                <div className="preview-controls-right">
                  {candidatePhoto && (
                    <span className="photo-active-badge">

                      📷 Candidate Photo Included

                    </span>
                  )}
                  {/* Page count indicator */}
                  <div

                    className={`page-indicator-badge ${

                      (estimatedPages === 1 || isOnePageFit)

                        ? "badge-single"

                        : "badge-multi"

                    }`}

                  >
                    <span className="page-badge-dot"></span>
                    <span className="page-badge-text">
                      {(estimatedPages === 1 || isOnePageFit)

                        ? "Standard A4 • 1 Page"

                        : `Standard A4 • ${estimatedPages} Pages`}
                    </span>
                  </div>
                </div>
              </div>
              {/* MICROSOFT WORD INTERACTIVE EDITING TOOLBAR */}
              <div className="word-format-banner">
                <div className="word-banner-left">
                  <div className="word-badge-group">
                    <span className="word-doc-icon">📄</span>
                    <div>
                      <div className="word-title-main">Microsoft Word Document Format</div>
                      <div className="word-subtitle">
                        {isWordMode

                          ? "Interactive Direct Editing Active — Click any text or bullet below to edit manually!"

                          : "Preview Mode — Enable Manual Edit Mode to type directly into the document"}
                      </div>
                    </div>
                  </div>
                  <button

                    type="button"

                    className={`btn-word-toggle ${isWordMode ? "active" : ""}`}

                    onClick={() => setIsWordMode(!isWordMode)}

                    title="Toggle Word Direct Editing Mode"

                  >
                    {isWordMode ? "✏️ Word Edit Mode: ON" : "👁 Read Only (Click to Edit)"}
                  </button>
                  <button

                    type="button"

                    className={`btn-word-toggle ${isOnePageFit ? "active" : ""}`}

                    onClick={handleToggleTailoredSinglePage}

                    title="Fit content strictly to 1 page A4 matching single-page resume layout"

                    style={isOnePageFit ? { background: "#166534", color: "#ffffff", borderColor: "#166534" } : {}}

                  >
                    {isOnePageFit ? "✓ 1-Page Fit: ON" : "📄 Fit to 1 Page"}
                  </button>
                  {saveIndicator && (
                    <span className="word-save-pill animate-fade">
                      {saveIndicator}
                    </span>
                  )}
                </div>
                <div className="word-banner-right">
                  <button

                    type="button"

                    className={`btn-word-download-fast btn-refresh-resume ${isRefreshing ? "spinning" : ""}`}

                    onClick={handleRefreshResume}

                    disabled={isRefreshing}

                    title="Refresh and re-tailor resume with fresh AI optimization"

                  >
                    <span className="refresh-icon">🔄</span>
                    <span>{isRefreshing ? "Refreshing..." : "Refresh Resume"}</span>
                  </button>
                  <select

                    className="btn-word-download-fast banner-font-btn"

                    value={resumeFont}

                    onChange={(e) => handleSelectionFontChange(e.target.value, "multi")}

                    title="Change Font of Selected Text (or Whole Document)"

                  >
                    <option value="">Font: Arial (Default)</option>
                    <option value="Arial, sans-serif">Arial</option>
                    <option value="Calibri, sans-serif">Calibri</option>
                    <option value="'Times New Roman', serif">Times New Roman</option>
                    <option value="Georgia, serif">Georgia</option>
                  </select>
                  <div className="banner-size-btn-group" title="Highlight any text in resume to increase/decrease its size">
                    <button

                      type="button"

                      className="btn-word-download-fast btn-size-adjust"

                      onMouseDown={(e) => e.preventDefault()}

                      onClick={() => handleSelectionSizeAdjust(-1, "multi")}

                      title="Decrease font size of selected text (A−)"

                    >

                      A−

                    </button>
                    <span className="banner-size-indicator" title="Highlight any text in the resume to resize">

                      Size

                    </span>
                    <button

                      type="button"

                      className="btn-word-download-fast btn-size-adjust"

                      onMouseDown={(e) => e.preventDefault()}

                      onClick={() => handleSelectionSizeAdjust(1, "multi")}

                      title="Increase font size of selected text (A+)"

                    >

                      A+

                    </button>
                  </div>
                  <button

                    type="button"

                    className="btn-word-download-fast"

                    onClick={handleDownload}

                    disabled={isDownloading}

                    title="Export clean formatted Microsoft Word (.docx) file"

                  >
                    {isDownloading ? "Generating DOCX..." : "📥 Word (.docx)"}
                  </button>
                  <button

                    type="button"

                    className="btn-word-download-fast btn-pdf-download-fast"

                    onClick={handleDownloadPdf}

                    disabled={isDownloadingPdf}

                    title="Export clean formatted PDF file"

                  >
                    {isDownloadingPdf ? "Generating PDF..." : "📄 PDF (.pdf)"}
                  </button>
                </div>
              </div>
              <div className="preview-with-ats-layout">
              <div className="resume-viewport">
                <ResumeSectionErrorBoundary>
                <div

                  className={`resume-paper ${

                    isOnePageFit

                      ? "compact-1page"

                      : ""

                  } ${isWordMode ? "word-mode-active" : ""}`}

                  ref={resumeRef}

                  onMouseDown={() => {
                    lastActiveResumeRef.current = "multi";
                  }}

                  style={{

                    ...(resumeFont ? { fontFamily: resumeFont } : {}),
                    ...(documentFontDelta !== 0
                      ? { zoom: Math.max(0.75, Math.min(1.25, 1 + documentFontDelta * 0.04)) }
                      : {})
                  }}

                >
                  {/* Page boundary indicators */}
                  {pageBreaks.map((pb) => (
                    <div

                      key={pb.page}

                      className="page-boundary-guide"

                      style={{ top: `${pb.top}px` }}

                    >
                      <span className="page-boundary-tag">{pb.label}</span>
                    </div>
                  ))}
                  {/* Header: Clean Single-Column ATS Layout */}
                  <div className={`resume-paper-header ${includePhotoInExport && candidatePhoto ? "has-photo" : ""}`}>
                    {includePhotoInExport && candidatePhoto && (
                      <div className="candidate-photo-wrapper">
                        <img

                          src={candidatePhoto}

                          alt={resumeData.name || "Candidate Photo"}

                          className="candidate-header-avatar"

                        />
                      </div>
                    )}
                    <div className="candidate-header-info">
                      <EditableResumeText
                        as="h2"
                        className={`candidate-name ${isWordMode ? "word-editable" : ""}`}
                        value={formatCandidateName(resumeData.name)}
                        editable={isWordMode}
                        onCommit={(val) => updateField("name", val)}
                        title={isWordMode ? "Click to edit candidate name" : ""}
                      />
                      <div className="candidate-contact">
                        {(() => {
                          const contactObj = getNormalizedContact(resumeData.contact);
                          const items = [];
                          if (contactObj.email) {
                            items.push(
                              <span key="email" className="contact-field-item">
                                <EditableResumeText
                                  as="span"
                                  className={`contact-val ${isWordMode ? "word-editable" : ""}`}
                                  value={contactObj.email}
                                  editable={isWordMode}
                                  onCommit={(val) => updateContactField("email", val)}
                                  title={isWordMode ? "Click to edit email" : ""}
                                />
                              </span>
                            );
                          }
                          if (contactObj.phone) {
                            items.push(
                              <span key="phone" className="contact-field-item">
                                <EditableResumeText
                                  as="span"
                                  className={`contact-val ${isWordMode ? "word-editable" : ""}`}
                                  value={formatPhoneDisplay(contactObj.phone)}
                                  editable={isWordMode}
                                  onCommit={(val) => updateContactField("phone", val)}
                                  title={isWordMode ? "Click to edit phone" : ""}
                                />
                              </span>
                            );
                          }
                          if (contactObj.location) {
                            items.push(
                              <span key="location" className="contact-field-item">
                                <EditableResumeText
                                  as="span"
                                  className={`contact-val ${isWordMode ? "word-editable" : ""}`}
                                  value={contactObj.location}
                                  editable={isWordMode}
                                  onCommit={(val) => updateContactField("location", val)}
                                  title={isWordMode ? "Click to edit location" : ""}
                                />
                              </span>
                            );
                          }
                          if (contactObj.linkedin) {
                            items.push(
                              <a
                                key="linkedin"
                                href={contactObj.linkedin.startsWith("http") ? contactObj.linkedin : `https://${contactObj.linkedin.replace(/^https?:\/\//, "")}`}
                                target="_blank"
                                rel="noreferrer"
                                className="contact-link"
                                title="Open LinkedIn Profile"
                              >
                                <EditableResumeText as="span" className="contact-val" value={formatContactUrlDisplay(contactObj.linkedin)} editable={false} />
                              </a>
                            );
                          }
                          if (contactObj.github) {
                            items.push(
                              <a
                                key="github"
                                href={contactObj.github.startsWith("http") ? contactObj.github : `https://${contactObj.github.replace(/^https?:\/\//, "")}`}
                                target="_blank"
                                rel="noreferrer"
                                className="contact-link"
                                title="Open GitHub Profile"
                              >
                                <EditableResumeText as="span" className="contact-val" value={formatContactUrlDisplay(contactObj.github)} editable={false} />
                              </a>
                            );
                          }
                          return items.map((item, idx) => (
                            <span key={idx} style={{ display: "inline-flex", alignItems: "center" }}>
                              {idx > 0 && <EditableResumeText as="span" className="contact-sep" value="|" editable={false} />}
                              {item}
                            </span>
                          ));
                        })()}
                      </div>
                    </div>
                  </div>
                  {/* Summary */}
                  <div className="resume-paper-block">
                    <EditableResumeText as="h4" className="resume-sec-title" value="Summary" editable={false} />
                    <EditableResumeText
                      as="p"
                      className={`resume-summary-text ${isWordMode ? "word-editable" : ""}`}
                      value={resumeData.summary}
                      editable={isWordMode}
                      onCommit={(val) => updateField("summary", val)}
                      title={isWordMode ? "Click to edit summary directly" : ""}
                    />
                  </div>
                  {/* Skills */}
                  <div className="resume-paper-block">
                    <EditableResumeText as="h4" className="resume-sec-title" value="Skills" editable={false} />
                    <div className="resume-skills-block">
                      {Array.isArray(resumeData.skills) ? (
                        resumeData.skills.some((s) => s && typeof s === "object" && "category" in s) ? (
                          resumeData.skills.slice(0, 12).map((sec, sIdx) => {
                            if (!sec || !sec.category || !Array.isArray(sec.items) || sec.items.length === 0) {
                              return null;
                            }
                            return (
                              <div key={`${sec.category}-${sIdx}`} className="resume-skill-row">
                                <EditableResumeText
                                  as="strong"
                                  className={isWordMode ? "word-editable" : ""}
                                  value={`${sec.category}: `}
                                  editable={isWordMode}
                                  onCommit={(val) => updateSkillCategory(sec.category, null, val)}
                                  title={isWordMode ? "Click to edit skill category name" : ""}
                                />
                                <EditableResumeText
                                  as="span"
                                  className={isWordMode ? "word-editable" : ""}
                                  value={sec.items.join(", ")}
                                  editable={isWordMode}
                                  onCommit={(val) => updateSkillCategory(sec.category, val)}
                                  title={isWordMode ? `Click to edit ${sec.category}` : ""}
                                />
                              </div>
                            );
                          })
                        ) : (
                          <div className="resume-skill-row">
                            <EditableResumeText as="strong" value="Skills: " editable={false} />
                            <EditableResumeText
                              as="span"
                              className={isWordMode ? "word-editable" : ""}
                              value={resumeData.skills.join(", ")}
                              editable={isWordMode}
                              onCommit={(val) => updateField("skills", val.split(",").map((s) => s.trim()).filter(Boolean))}
                              title={isWordMode ? "Click to edit skills list" : ""}
                            />
                          </div>
                        )
                      ) : resumeData.skills && typeof resumeData.skills === "object" ? (
                        Object.entries(resumeData.skills).map(([cat, list]) => {
                          if (
                            cat === "missing_from_resume" ||
                            cat === "matching_with_jd" ||
                            cat === "targeted_jd_stack" ||
                            cat === "Targeted JD Stack" ||
                            !list ||
                            list.length === 0
                          )
                            return null;
                          const label = cat.replace(/_/g, " ");
                          return (
                            <div key={cat} className="resume-skill-row">
                              <EditableResumeText as="strong" value={`${label}: `} editable={false} />
                              <EditableResumeText
                                as="span"
                                className={isWordMode ? "word-editable" : ""}
                                value={Array.isArray(list) ? list.join(", ") : String(list)}
                                editable={isWordMode}
                                onCommit={(val) => updateSkillCategory(cat, val)}
                                title={isWordMode ? `Click to edit ${label}` : ""}
                              />
                            </div>
                          );
                        })
                      ) : (
                        <EditableResumeText as="p" value={String(resumeData.skills || "")} editable={false} />
                      )}
                    </div>
                  </div>
                  {/* Experience */}
                  {safeArray(resumeData.experience).length > 0 && (
                    <div className="resume-paper-block">
                      <EditableResumeText as="h4" className="resume-sec-title" value="Experience" editable={false} />
                      {safeArray(resumeData.experience).map((job, idx) => (
                        <div key={idx} className="resume-exp-item">
                          <div className="exp-line-header">
                            <div className="exp-title-company-wrap">
                              <EditableResumeText
                                as="span"
                                className={`exp-role ${isWordMode ? "word-editable" : ""}`}
                                value={job.role || job.title}
                                editable={isWordMode}
                                onCommit={(val) => updateExpField(idx, "role", val)}
                                title={isWordMode ? "Click to edit job role" : ""}
                              />
                              {job.company && (
                                <>
                                  <EditableResumeText as="span" className="exp-pipe-sep" value="|" editable={false} />
                                  <EditableResumeText
                                    as="span"
                                    className={`exp-company exp-company-highlight ${isWordMode ? "word-editable" : ""}`}
                                    value={job.company}
                                    editable={isWordMode}
                                    onCommit={(val) => updateExpField(idx, "company", val)}
                                    title={isWordMode ? "Click to edit company name" : ""}
                                  />
                                </>
                              )}
                              {job.location && (
                                <EditableResumeText
                                  as="span"
                                  className="exp-location-inline"
                                  value={` • ${job.location}`}
                                  editable={false}
                                />
                              )}
                            </div>
                            <EditableResumeText
                              as="span"
                              className={`exp-duration ${isWordMode ? "word-editable" : ""}`}
                              value={job.duration || job.dates}
                              editable={isWordMode}
                              onCommit={(val) => updateExpField(idx, "duration", val)}
                              title={isWordMode ? "Click to edit duration" : ""}
                            />
                          </div>
                          <ul className="exp-bullets">
                            {safeArray(job.bullets)
                              .map((b, origIdx) => ({ b, origIdx }))
                              .filter(({ b }) => b && (typeof b === "string" ? cleanBulletText(b).length > 0 : true))
                              .map(({ b, origIdx }) => (
                              <li key={origIdx} className="word-bullet-item">
                                <EditableResumeText
                                  as="span"
                                  className={`bullet-text ${isWordMode ? "word-editable" : ""}`}
                                  value={cleanBulletText(b)}
                                  editable={isWordMode}
                                  onCommit={(val) => updateExpBullet(idx, origIdx, val)}
                                  title={isWordMode ? "Click to edit bullet" : ""}
                                />
                                {isWordMode && (
                                  <button
                                    type="button"
                                    className="btn-delete-bullet"
                                    onClick={() => deleteExpBullet(idx, origIdx)}
                                    title="Delete this bullet point"
                                  >
                                    ✕
                                  </button>
                                )}
                              </li>
                            ))}
                          </ul>
                        </div>
                      ))}
                    </div>
                  )}
                  {/* Projects */}
                  {safeArray(resumeData.projects).length > 0 && (
                    <div className="resume-paper-block">
                      <EditableResumeText as="h4" className="resume-sec-title" value="Projects" editable={false} />
                      {safeArray(resumeData.projects).map((proj, idx) => (
                        <div key={idx} className="resume-proj-item">
                          <div className="proj-line-header">
                            <EditableResumeText
                              as="span"
                              className={`proj-name ${isWordMode ? "word-editable" : ""}`}
                              value={proj.name || proj.title}
                              editable={isWordMode}
                              onCommit={(val) => updateProjField(idx, "name", val)}
                              title={isWordMode ? "Click to edit project name" : ""}
                            />
                            {proj.technologies && (
                              <span className="proj-tech">
                                <EditableResumeText as="span" value="(" editable={false} />
                                <EditableResumeText
                                  as="span"
                                  className={isWordMode ? "word-editable" : ""}
                                  value={proj.technologies}
                                  editable={isWordMode}
                                  onCommit={(val) => updateProjField(idx, "technologies", val)}
                                  title={isWordMode ? "Click to edit tech stack" : ""}
                                />
                                <EditableResumeText as="span" value=")" editable={false} />
                              </span>
                            )}
                          </div>
                          {/* Project screenshot / photo thumbnail if present */}
                          {(proj.image || proj.photo) && (
                            <div className="proj-screenshot-wrapper">
                              <div
                                className="proj-screenshot-thumb"
                                onClick={() => setLightboxImage(proj.image || proj.photo)}
                                title="Click to view full-resolution screenshot"
                              >
                                <img
                                  src={proj.image || proj.photo}
                                  alt={proj.name || "Project Screenshot"}
                                  className="proj-screenshot-img"
                                />
                                <span className="proj-zoom-pill">🔍 Zoom Screenshot</span>
                              </div>
                              <button
                                type="button"
                                className="proj-remove-photo-pill"
                                onClick={() => handleRemoveProjectPhoto(idx)}
                                title="Remove photo from this project"
                              >
                                ✕ Remove Photo
                              </button>
                            </div>
                          )}
                          <ul className="proj-bullets">
                            {safeArray(proj.bullets)
                              .map((b, origIdx) => ({ b, origIdx }))
                              .filter(({ b }) => b && (typeof b === "string" ? cleanBulletText(b).length > 0 : true))
                              .map(({ b, origIdx }) => (
                              <li key={origIdx} className="word-bullet-item">
                                <EditableResumeText
                                  as="span"
                                  className={`bullet-text ${isWordMode ? "word-editable" : ""}`}
                                  value={cleanBulletText(b)}
                                  editable={isWordMode}
                                  onCommit={(val) => updateProjBullet(idx, origIdx, val)}
                                  title={isWordMode ? "Click to edit project bullet" : ""}
                                />
                                {isWordMode && (
                                  <button
                                    type="button"
                                    className="btn-delete-bullet"
                                    onClick={() => deleteProjBullet(idx, origIdx)}
                                    title="Delete this bullet point"
                                  >
                                    ✕
                                  </button>
                                )}
                              </li>
                            ))}
                          </ul>
                        </div>
                      ))}
                    </div>
                  )}
                  {/* Education */}
                  {safeArray(resumeData.education).length > 0 && (
                    <div className="resume-paper-block">
                      <EditableResumeText as="h4" className="resume-sec-title" value="Education" editable={false} />
                      {safeArray(resumeData.education).map((rawEdu, idx) => {
                        const edu = formatEducationItem(rawEdu);
                        return (
                          <div key={idx} className="resume-edu-item">
                            <div className="edu-line-header">
                              <EditableResumeText
                                as="span"
                                className={`edu-inst ${isWordMode ? "word-editable" : ""}`}
                                value={edu.instLine}
                                editable={isWordMode}
                                onCommit={(val) => updateEduField(idx, "institution", val)}
                                title={isWordMode ? "Click to edit institution" : ""}
                              />
                              {edu.year && (
                                <EditableResumeText
                                  as="span"
                                  className={`edu-duration ${isWordMode ? "word-editable" : ""}`}
                                  value={edu.year}
                                  editable={isWordMode}
                                  onCommit={(val) => updateEduField(idx, "year", val)}
                                  title={isWordMode ? "Click to edit year" : ""}
                                />
                              )}
                            </div>
                            <div className="edu-line-sub">
                              <EditableResumeText
                                as="span"
                                className={`edu-degree ${isWordMode ? "word-editable" : ""}`}
                                value={edu.degreeLine}
                                editable={isWordMode}
                                onCommit={(val) => updateEduField(idx, "degree", val)}
                                title={isWordMode ? "Click to edit degree" : ""}
                              />
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  )}
                  {/* Certifications */}
                  {safeArray(resumeData.certifications).length > 0 && (
                    <div className="resume-paper-block">
                      <EditableResumeText as="h4" className="resume-sec-title" value="Certifications" editable={false} />
                      <ul className="cert-list">
                        {safeArray(resumeData.certifications).map((cert, idx) => (
                          <li key={idx} className="word-bullet-item">
                            <EditableResumeText
                              as="span"
                              className={`bullet-text ${isWordMode ? "word-editable" : ""}`}
                              value={cert}
                              editable={isWordMode}
                              onCommit={(val) => updateCert(idx, val)}
                              title={isWordMode ? "Click to edit certification" : ""}
                            />
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>
                </ResumeSectionErrorBoundary>
              </div>
              {renderAtsReportSidebar()}
              </div>
              {renderSuggestedProjectsPanel()}
            </section>
            {/* SECTION 5: DOWNLOAD */}
            <section className="dashboard-section download-section">
              <div className="section-title-wrap">
                <span className="section-num">05</span>
                <h3>Download Clean Document</h3>
              </div>
              <div className="download-box">
                <div className="download-info">
                  <h4>Ready for Job Application</h4>
                  <p>
                    Download your ATS-safe resume in Microsoft Word (.docx) or text-selectable PDF (.pdf) format. Single-column, standard typography, real bullets, and clean metadata ready for Workday, Greenhouse, Lever, Taleo, iCIMS, SuccessFactors, and TCS iON.
                  </p>
                  {candidatePhoto && (
                    <label style={{ display: "inline-flex", alignItems: "center", gap: "8px", marginTop: "8px", fontSize: "13px", color: "#334155", cursor: "pointer" }}>
                      <input
                        type="checkbox"
                        checked={includePhotoInExport}
                        onChange={(e) => setIncludePhotoInExport(e.target.checked)}
                      />
                      <span>Include candidate photo in exported resume (off by default for ATS safety)</span>
                    </label>
                  )}
                </div>
                <div className="download-buttons-wrapper">
                  <button

                    className="download-cta-btn download-docx-cta-btn"

                    onClick={handleDownload}

                    disabled={isDownloading}

                    title="Download Microsoft Word .docx format"

                  >
                    {isDownloading ? (
                      <span className="btn-spinner-content">
                        <span className="spinner" /> Generating DOCX...

                      </span>
                    ) : (
                      <>
                        <span className="btn-icon">📥</span>
                        <span>Download Tailored Resume (.docx)</span>
                      </>
                    )}
                  </button>
                  <button

                    className="download-cta-btn download-pdf-cta-btn"

                    onClick={handleDownloadPdf}

                    disabled={isDownloadingPdf}

                    title="Download ATS-friendly PDF format"

                  >
                    {isDownloadingPdf ? (
                      <span className="btn-spinner-content">
                        <span className="spinner" /> Generating PDF...

                      </span>
                    ) : (
                      <>
                        <span className="btn-icon">📄</span>
                        <span>Download Tailored Resume (.pdf)</span>
                      </>
                    )}
                  </button>
                </div>
              </div>
            </section>

            {/* AI CHATBOX COPILOT FOR 1-PAGE RESUME */}
            <ResumeCopilotChat
              title="AI Resume Copilot Chat"
              subtitle="Type your problem, upload, or paste (Ctrl+V) any screenshot / photo like ChatGPT — the AI extracts the details and updates the 1-Page Resume below in real time!"
              statusLabel="1-Page Resume Synced"
              messages={singlePageChatMessages}
              input={singlePageChatInput}
              onInputChange={setSinglePageChatInput}
              attachedImages={singlePageChatAttachedImages}
              onClearImages={() => setSinglePageChatAttachedImages([])}
              onAttachImages={(files) => attachImagesToState(files, setSinglePageChatAttachedImages)}
              onRemoveImage={(id) => removeImageFromState(id, setSinglePageChatAttachedImages)}
              onPaste={createChatPasteHandler(setSinglePageChatAttachedImages)}
              isDragging={isSinglePageChatDragging}
              onDragStateChange={setIsSinglePageChatDragging}
              isSubmitting={isSinglePageChatSubmitting}
              suggestions={SINGLE_PAGE_QUICK_PROMPTS}
              onSubmit={handleSinglePageChatSubmit}
              onZoomImage={setLightboxImage}
              placeholder="Type anything to change in your 1-page resume or paste screenshot (Ctrl+V)..."
              submitLabel="Update Resume"
              typingText="Analyzing your problem & screenshot, extracting details, and updating 1-page resume in real time..."
            />

            {/* SECTION 4: AI TAILORED RESUME PREVIEW — SINGLE-PAGE RESUME */}
            <section className="dashboard-section resume-preview-section">
              <div className="section-title-wrap resume-preview-header-wrap">
                <div className="section-title-left">
                  <span className="section-num" style={{ background: "#166534", color: "#ffffff" }}>04</span>
                  <div style={{ display: "flex", alignItems: "center", gap: "10px", flexWrap: "wrap" }}>
                    <h3 style={{ margin: 0 }}>AI Tailored Resume Preview — Single-Page Resume</h3>
                    <span className="mode-badge-pill" style={{ background: "#dcfce7", color: "#166534", borderColor: "#86efac" }}>
                      ✓ 1-Page Fit Active
                    </span>
                  </div>
                </div>

                <div className="preview-controls-right" style={{ display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
                  {candidatePhoto && (
                    <span className="photo-active-badge">
                      📷 Candidate Photo Included
                    </span>
                  )}
                  {autoBalanceLayout && singlePageLayoutMetrics.fitStatus === "expanded" && (
                    <span className="layout-engine-badge" title="Content distributed evenly across A4 height to eliminate bottom whitespace">
                      📐 ATS Space Balanced • 100% Page Fill
                    </span>
                  )}
                  {autoBalanceLayout && singlePageLayoutMetrics.fitStatus === "balanced" && (
                    <span className="layout-engine-badge" title="Content naturally fills the page">
                      ✓ Balanced A4 Density ({singlePageLayoutMetrics.utilizationPct}%)
                    </span>
                  )}
                  {autoBalanceLayout && singlePageLayoutMetrics.fitStatus === "compacted" && (
                    <span className="layout-engine-badge" style={{ background: "#f0f9ff", color: "#0369a1", borderColor: "#bae6fd" }} title="Spacing micro-compacted to guarantee single page fit">
                      ⚡ Auto-Compacted • 1 Page Fit
                    </span>
                  )}
                  <div className="page-indicator-badge badge-single">
                    <span className="page-badge-dot"></span>
                    <span className="page-badge-text">Standard A4 • 1 Page</span>
                  </div>
                </div>
              </div>

              {/* MICROSOFT WORD INTERACTIVE EDITING TOOLBAR */}
              <div className="word-format-banner">
                <div className="word-banner-left">
                  <div className="word-badge-group">
                    <span className="word-doc-icon">📄</span>
                    <div>
                      <div className="word-title-main">Microsoft Word Document Format</div>
                      <div className="word-subtitle">
                        {singlePageWordMode
                          ? "Interactive Direct Editing Active — Click any text or bullet below to edit manually!"
                          : "Preview Mode — Enable Manual Edit Mode to type directly into the document"}
                      </div>
                    </div>
                  </div>
                  <button
                    type="button"
                    className={`btn-word-toggle ${singlePageWordMode ? "active" : ""}`}
                    onClick={() => setSinglePageWordMode(!singlePageWordMode)}
                    title="Toggle Word Direct Editing Mode"
                  >
                    {singlePageWordMode ? "✏️ Word Edit Mode: ON" : "👁 Read Only (Click to Edit)"}
                  </button>
                  {singlePageSaveIndicator && (
                    <span className="word-save-pill animate-fade">
                      {singlePageSaveIndicator}
                    </span>
                  )}
                </div>
                <div className="word-banner-right">
                  {/* UNDO / REDO BUTTON GROUP */}
                  <div className="undo-redo-btn-group" title="Undo (Ctrl+Z) / Redo (Ctrl+Y)">
                    <button
                      type="button"
                      className="btn-undo-redo"
                      onClick={undoResumeData}
                      disabled={resumeHistory.length === 0}
                      title="Undo last change"
                    >
                      ↶ Undo
                    </button>
                    <button
                      type="button"
                      className="btn-undo-redo"
                      onClick={redoResumeData}
                      disabled={resumeFuture.length === 0}
                      title="Redo next change"
                    >
                      ↷ Redo
                    </button>
                  </div>

                  <button
                    type="button"
                    className="btn-refresh-resume"
                    onClick={handleSinglePageRefresh}
                    disabled={isSinglePageRefreshing}
                    title="Re-layout single-page resume with optimized density"
                  >
                    {isSinglePageRefreshing ? (
                      <span className="refresh-spinner animate-spin">⟳</span>
                    ) : (
                      <span>🔄</span>
                    )}
                    <span>{isSinglePageRefreshing ? "Refreshing..." : "Refresh Resume"}</span>
                  </button>

                  {/* FONT SELECTOR */}
                  <select
                    className="resume-font-select"
                    value={resumeFont}
                    onChange={(e) => handleSelectionFontChange(e.target.value, "single")}
                    title="Change resume typography font family"
                  >
                    <option value="">Font: Arial (Default)</option>
                    <option value="'Arial', sans-serif">Arial</option>
                    <option value="'Calibri', 'Carlito', sans-serif">Calibri</option>
                    <option value="'Times New Roman', 'Liberation Serif', serif">Times New Roman</option>
                    <option value="Georgia, serif">Georgia</option>
                  </select>

                  <div className="banner-size-btn-group" title="Highlight any text in resume to increase/decrease its size">
                    <button
                      type="button"
                      className="btn-word-download-fast btn-size-adjust"
                      onMouseDown={(e) => e.preventDefault()}
                      onClick={() => handleSelectionSizeAdjust(-1, "single")}
                      title="Decrease font size of selected text (A−)"
                    >
                      A−
                    </button>
                    <span className="banner-size-indicator" title="Highlight any text in the resume to resize">
                      Size
                    </span>
                    <button
                      type="button"
                      className="btn-word-download-fast btn-size-adjust"
                      onMouseDown={(e) => e.preventDefault()}
                      onClick={() => handleSelectionSizeAdjust(1, "single")}
                      title="Increase font size of selected text (A+)"
                    >
                      A+
                    </button>
                  </div>

                  <button
                    type="button"
                    className="btn-word-download-fast"
                    onClick={handleDownloadSinglePageDocx}
                    disabled={isSinglePageDownloading}
                    title="Export clean formatted Microsoft Word (.docx) file"
                  >
                    {isSinglePageDownloading ? "Generating DOCX..." : "📥 Word (.docx)"}
                  </button>

                  <button
                    type="button"
                    className="btn-word-download-fast btn-pdf-download-fast"
                    onClick={handleDownloadSinglePagePdf}
                    disabled={isSinglePageDownloadingPdf}
                    title="Export clean formatted PDF file"
                  >
                    {isSinglePageDownloadingPdf ? "Generating PDF..." : "📄 PDF (.pdf)"}
                  </button>
                </div>
              </div>

              {/* Single-Page Resume Paper Container */}
              <div className="preview-with-ats-layout">
              <div className="fresher-preview-container">
                <ResumeSectionErrorBoundary>
                {resumeData ? (
                  <div
                    ref={singlePageResumeRef}
                    className={`single-page-resume-paper density-${singlePageDensity}`}
                    onMouseDown={() => {
                      lastActiveResumeRef.current = "single";
                    }}
                    style={{
                      ...(resumeFont ? { fontFamily: resumeFont } : {})
                    }}
                  >
                    {/* 1. Header: Clean Classic Layout Matching Resume 1 */}
                    <div className="resume-paper-header">
                      <div className="candidate-header-info">
                        <EditableResumeText
                          as="h2"
                          className={`candidate-name ${singlePageWordMode ? "word-editable" : ""}`}
                          value={formatCandidateName(resumeData.name)}
                          editable={singlePageWordMode}
                          onCommit={(val) => updateField("name", val)}
                          title={singlePageWordMode ? "Click to edit candidate name" : ""}
                        />
                        <div className="candidate-contact">
                          {(() => {
                            const contactObj = getNormalizedContact(resumeData.contact);
                            const items = [];
                            if (contactObj.email) {
                              items.push(
                                <span key="email" className="contact-field-item">
                                  <EditableResumeText
                                    as="span"
                                    className={`contact-val ${singlePageWordMode ? "word-editable" : ""}`}
                                    value={contactObj.email}
                                    editable={singlePageWordMode}
                                    onCommit={(val) => updateContactField("email", val)}
                                    title={singlePageWordMode ? "Click to edit email" : ""}
                                  />
                                </span>
                              );
                            }
                            if (contactObj.phone) {
                              items.push(
                                <span key="phone" className="contact-field-item">
                                  <EditableResumeText
                                    as="span"
                                    className={`contact-val ${singlePageWordMode ? "word-editable" : ""}`}
                                    value={formatPhoneDisplay(contactObj.phone)}
                                    editable={singlePageWordMode}
                                    onCommit={(val) => updateContactField("phone", val)}
                                    title={singlePageWordMode ? "Click to edit phone" : ""}
                                  />
                                </span>
                              );
                            }
                            if (contactObj.location) {
                              items.push(
                                <span key="location" className="contact-field-item">
                                  <EditableResumeText
                                    as="span"
                                    className={`contact-val ${singlePageWordMode ? "word-editable" : ""}`}
                                    value={contactObj.location}
                                    editable={singlePageWordMode}
                                    onCommit={(val) => updateContactField("location", val)}
                                    title={singlePageWordMode ? "Click to edit location" : ""}
                                  />
                                </span>
                              );
                            }
                            if (contactObj.linkedin) {
                              items.push(
                                <a
                                  key="linkedin"
                                  href={contactObj.linkedin.startsWith("http") ? contactObj.linkedin : `https://${contactObj.linkedin.replace(/^https?:\/\//, "")}`}
                                  target="_blank"
                                  rel="noreferrer"
                                  className="contact-link"
                                  title="Open LinkedIn Profile"
                                >
                                  <EditableResumeText as="span" className="contact-val" value={formatContactUrlDisplay(contactObj.linkedin)} editable={false} />
                                </a>
                              );
                            }
                            if (contactObj.github) {
                              items.push(
                                <a
                                  key="github"
                                  href={contactObj.github.startsWith("http") ? contactObj.github : `https://${contactObj.github.replace(/^https?:\/\//, "")}`}
                                  target="_blank"
                                  rel="noreferrer"
                                  className="contact-link"
                                  title="Open GitHub Profile"
                                >
                                  <EditableResumeText as="span" className="contact-val" value={formatContactUrlDisplay(contactObj.github)} editable={false} />
                                </a>
                              );
                            }
                            return items.map((item, idx) => (
                              <span key={idx} style={{ display: "inline-flex", alignItems: "center" }}>
                                {idx > 0 && <EditableResumeText as="span" className="contact-sep" value="|" editable={false} />}
                                {item}
                              </span>
                            ));
                          })()}
                        </div>
                      </div>
                      {includePhotoInExport && candidatePhoto && (
                        <div className="candidate-header-photo-wrap">
                          <img
                            src={candidatePhoto}
                            alt="Candidate"
                            className="candidate-header-photo"
                          />
                        </div>
                      )}
                    </div>

                    {/* 2. Summary */}
                    {resumeData.summary && (
                      <div className="resume-paper-block">
                        <EditableResumeText as="h4" className="resume-sec-title" value="Summary" editable={false} />
                        <EditableResumeText
                          as="p"
                          className={`resume-summary-text ${singlePageWordMode ? "word-editable" : ""}`}
                          value={resumeData.summary}
                          editable={singlePageWordMode}
                          onCommit={(val) => updateField("summary", val)}
                          title={singlePageWordMode ? "Click to edit summary directly" : ""}
                        />
                      </div>
                    )}

                    {/* 3. Skills */}
                    {resumeData.skills && (
                      <div className="resume-paper-block">
                        <EditableResumeText as="h4" className="resume-sec-title" value="Skills" editable={false} />
                        <div className="resume-skills-block">
                          {Array.isArray(resumeData.skills) ? (
                            resumeData.skills.some((s) => s && typeof s === "object" && "category" in s) ? (
                              resumeData.skills.slice(0, 12).map((sec, sIdx) => {
                                if (!sec || !sec.category || !Array.isArray(sec.items) || sec.items.length === 0) {
                                  return null;
                                }
                                return (
                                  <div key={`${sec.category}-${sIdx}`} className="resume-skill-row">
                                    <EditableResumeText
                                      as="strong"
                                      className={singlePageWordMode ? "word-editable" : ""}
                                      value={`${sec.category}: `}
                                      editable={singlePageWordMode}
                                      onCommit={(val) => updateSkillCategory(sec.category, null, val)}
                                      title={singlePageWordMode ? "Click to edit skill category name" : ""}
                                    />
                                    <EditableResumeText
                                      as="span"
                                      className={singlePageWordMode ? "word-editable" : ""}
                                      value={sec.items.join(", ")}
                                      editable={singlePageWordMode}
                                      onCommit={(val) => updateSkillCategory(sec.category, val)}
                                      title={singlePageWordMode ? `Click to edit ${sec.category}` : ""}
                                    />
                                  </div>
                                );
                              })
                            ) : (
                              <div className="resume-skill-row">
                                <EditableResumeText as="strong" value="Skills: " editable={false} />
                                <EditableResumeText
                                  as="span"
                                  className={singlePageWordMode ? "word-editable" : ""}
                                  value={resumeData.skills.join(", ")}
                                  editable={singlePageWordMode}
                                  onCommit={(val) => updateField("skills", val.split(",").map((s) => s.trim()).filter(Boolean))}
                                  title={singlePageWordMode ? "Click to edit skills list" : ""}
                                />
                              </div>
                            )
                          ) : resumeData.skills && typeof resumeData.skills === "object" ? (
                            Object.entries(resumeData.skills).map(([cat, list]) => {
                              if (
                                cat === "missing_from_resume" ||
                                cat === "matching_with_jd" ||
                                cat === "targeted_jd_stack" ||
                                cat === "Targeted JD Stack" ||
                                !list ||
                                (Array.isArray(list) && list.length === 0)
                              ) return null;
                              const label = cat.replace(/_/g, " ");
                              const valStr = Array.isArray(list) ? list.join(", ") : String(list);
                              if (!valStr.trim()) return null;
                              return (
                                <div key={cat} className="resume-skill-row">
                                  <EditableResumeText as="strong" value={`${label}: `} editable={false} />
                                  <EditableResumeText
                                    as="span"
                                    className={singlePageWordMode ? "word-editable" : ""}
                                    value={valStr}
                                    editable={singlePageWordMode}
                                    onCommit={(val) => updateSkillCategory(cat, val)}
                                    title={singlePageWordMode ? `Click to edit ${label}` : ""}
                                  />
                                </div>
                              );
                            })
                          ) : (
                            <EditableResumeText as="p" value={String(resumeData.skills || "")} editable={false} />
                          )}
                        </div>
                      </div>
                    )}

                    {/* 4. Experience */}
                    {safeArray(resumeData.experience).length > 0 && (
                      <div className="resume-paper-block">
                        <EditableResumeText as="h4" className="resume-sec-title" value="Experience" editable={false} />
                        {safeArray(resumeData.experience).map((job, idx) => (
                          <div key={idx} className="resume-exp-item">
                            <div className="exp-line-header">
                              <div className="exp-title-company-wrap">
                                <EditableResumeText
                                  as="span"
                                  className={`exp-role ${singlePageWordMode ? "word-editable" : ""}`}
                                  value={job.role || job.title}
                                  editable={singlePageWordMode}
                                  onCommit={(val) => updateExpField(idx, "role", val)}
                                  title={singlePageWordMode ? "Click to edit job role" : ""}
                                />
                                {job.company && (
                                  <>
                                    <EditableResumeText as="span" className="exp-pipe-sep" value="|" editable={false} />
                                    <EditableResumeText
                                      as="span"
                                      className={`exp-company exp-company-highlight ${singlePageWordMode ? "word-editable" : ""}`}
                                      value={job.company}
                                      editable={singlePageWordMode}
                                      onCommit={(val) => updateExpField(idx, "company", val)}
                                      title={singlePageWordMode ? "Click to edit company name" : ""}
                                    />
                                  </>
                                )}
                                {job.location && (
                                  <EditableResumeText
                                    as="span"
                                    className="exp-location-inline"
                                    value={` • ${job.location}`}
                                    editable={false}
                                  />
                                )}
                              </div>
                              <EditableResumeText
                                as="span"
                                className={`exp-duration ${singlePageWordMode ? "word-editable" : ""}`}
                                value={job.duration || job.dates}
                                editable={singlePageWordMode}
                                onCommit={(val) => updateExpField(idx, "duration", val)}
                                title={singlePageWordMode ? "Click to edit duration" : ""}
                              />
                            </div>
                            <ul className="exp-bullets">
                              {safeArray(job.bullets)
                                .map((b, origIdx) => ({ b, origIdx }))
                                .filter(({ b }) => b && (typeof b === "string" ? cleanBulletText(b).length > 0 : true))
                                .map(({ b, origIdx }) => (
                                  <li key={origIdx} className="word-bullet-item">
                                    <EditableResumeText
                                      as="span"
                                      className={`bullet-text ${singlePageWordMode ? "word-editable" : ""}`}
                                      value={cleanBulletText(b)}
                                      editable={singlePageWordMode}
                                      onCommit={(val) => updateExpBullet(idx, origIdx, val)}
                                      title={singlePageWordMode ? "Click to edit bullet" : ""}
                                    />
                                    {singlePageWordMode && (
                                      <button
                                        type="button"
                                        className="btn-delete-bullet"
                                        onClick={() => deleteExpBullet(idx, origIdx)}
                                        title="Delete bullet point"
                                      >
                                        ✕
                                      </button>
                                    )}
                                  </li>
                                ))}
                            </ul>
                          </div>
                        ))}
                      </div>
                    )}

                    {/* 5. Projects */}
                    {safeArray(resumeData.projects).length > 0 && (
                      <div className="resume-paper-block">
                        <EditableResumeText as="h4" className="resume-sec-title" value="Projects" editable={false} />
                        {safeArray(resumeData.projects).map((proj, idx) => (
                          <div key={idx} className="resume-proj-item">
                            <div className="proj-line-header">
                              <EditableResumeText
                                as="span"
                                className={`proj-name ${singlePageWordMode ? "word-editable" : ""}`}
                                value={proj.name || proj.title}
                                editable={singlePageWordMode}
                                onCommit={(val) => updateProjField(idx, "name", val)}
                                title={singlePageWordMode ? "Click to edit project name" : ""}
                              />
                              {proj.technologies && (
                                <span className="proj-tech">
                                  <EditableResumeText as="span" value="(" editable={false} />
                                  <EditableResumeText
                                    as="span"
                                    className={singlePageWordMode ? "word-editable" : ""}
                                    value={proj.technologies}
                                    editable={singlePageWordMode}
                                    onCommit={(val) => updateProjField(idx, "technologies", val)}
                                    title={singlePageWordMode ? "Click to edit tech stack" : ""}
                                  />
                                  <EditableResumeText as="span" value=")" editable={false} />
                                </span>
                              )}
                            </div>
                            <ul className="proj-bullets">
                              {safeArray(proj.bullets)
                                .map((b, origIdx) => ({ b, origIdx }))
                                .filter(({ b }) => b && (typeof b === "string" ? cleanBulletText(b).length > 0 : true))
                                .map(({ b, origIdx }) => (
                                  <li key={origIdx} className="word-bullet-item">
                                    <EditableResumeText
                                      as="span"
                                      className={`bullet-text ${singlePageWordMode ? "word-editable" : ""}`}
                                      value={cleanBulletText(b)}
                                      editable={singlePageWordMode}
                                      onCommit={(val) => updateProjBullet(idx, origIdx, val)}
                                      title={singlePageWordMode ? "Click to edit project bullet" : ""}
                                    />
                                    {singlePageWordMode && (
                                      <button
                                        type="button"
                                        className="btn-delete-bullet"
                                        onClick={() => deleteProjBullet(idx, origIdx)}
                                        title="Delete project bullet"
                                      >
                                        ✕
                                      </button>
                                    )}
                                  </li>
                                ))}
                            </ul>
                          </div>
                        ))}
                      </div>
                    )}

                    {/* 6. Education */}
                    {safeArray(resumeData.education).length > 0 && (
                      <div className="resume-paper-block">
                        <EditableResumeText as="h4" className="resume-sec-title" value="Education" editable={false} />
                        {safeArray(resumeData.education).map((rawEdu, idx) => {
                          const edu = formatEducationItem(rawEdu);
                          return (
                            <div key={idx} className="resume-edu-item">
                              <div className="edu-line-header">
                                <EditableResumeText
                                  as="span"
                                  className={`edu-inst ${singlePageWordMode ? "word-editable" : ""}`}
                                  value={edu.instLine}
                                  editable={singlePageWordMode}
                                  onCommit={(val) => updateEduField(idx, "institution", val)}
                                  title={singlePageWordMode ? "Click to edit institution" : ""}
                                />
                                {edu.year && (
                                  <EditableResumeText
                                    as="span"
                                    className={`edu-duration ${singlePageWordMode ? "word-editable" : ""}`}
                                    value={edu.year}
                                    editable={singlePageWordMode}
                                    onCommit={(val) => updateEduField(idx, "year", val)}
                                    title={singlePageWordMode ? "Click to edit year" : ""}
                                  />
                                )}
                              </div>
                              <div className="edu-line-sub">
                                <EditableResumeText
                                  as="span"
                                  className={`edu-degree ${singlePageWordMode ? "word-editable" : ""}`}
                                  value={edu.degreeLine}
                                  editable={singlePageWordMode}
                                  onCommit={(val) => updateEduField(idx, "degree", val)}
                                  title={singlePageWordMode ? "Click to edit degree" : ""}
                                />
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    )}

                    {/* 7. Certifications */}
                    {safeArray(resumeData.certifications).length > 0 && (
                      <div className="resume-paper-block">
                        <EditableResumeText as="h4" className="resume-sec-title" value="Certifications" editable={false} />
                        <ul className="cert-list">
                          {safeArray(resumeData.certifications).map((cert, idx) => (
                            <li key={idx} className="word-bullet-item">
                              <EditableResumeText
                                as="span"
                                className={`bullet-text ${singlePageWordMode ? "word-editable" : ""}`}
                                value={cert}
                                editable={singlePageWordMode}
                                onCommit={(val) => updateCert(idx, val)}
                                title={singlePageWordMode ? "Click to edit certification" : ""}
                              />
                              {singlePageWordMode && (
                                <button
                                  type="button"
                                  className="btn-delete-bullet"
                                  onClick={() => deleteCert(idx)}
                                  title="Delete certification"
                                >
                                  ✕
                                </button>
                              )}
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}
                  </div>
                ) : (
                  <div style={{ textAlign: "center", padding: "40px", color: "#64748b" }}>
                    Single-page fresher resume will appear here once generated.
                  </div>
                )}
                </ResumeSectionErrorBoundary>
              </div>
              {renderAtsReportSidebar()}
              </div>
            </section>
          </div>
        )}
      </main>
      {/* Lightbox Modal for Enlarged Screenshot Preview */}
      {lightboxImage && (
        <div className="lightbox-overlay" onClick={() => setLightboxImage(null)}>
          <div className="lightbox-modal" onClick={(e) => e.stopPropagation()}>
            <div className="lightbox-header">
              <span className="lightbox-title">📷 Attached Screenshot Preview</span>
              <button

                type="button"

                className="lightbox-close-btn"

                onClick={() => setLightboxImage(null)}

              >

                ✕ Close

              </button>
            </div>
            <div className="lightbox-body">
              <img src={lightboxImage} alt="Enlarged Screenshot" className="lightbox-img" />
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

export default App;

