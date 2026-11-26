// Small fetch wrapper and the shapes the API returns.

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

function teacherKey(): string {
  try {
    return sessionStorage.getItem("loopwise-teacher-key") ?? "";
  } catch {
    return "";
  }
}

export function setTeacherKey(key: string) {
  try {
    sessionStorage.setItem("loopwise-teacher-key", key);
  } catch {
    /* private mode: the key lasts for this page only */
  }
}

export async function api<T = any>(path: string, options: { method?: string; json?: unknown; form?: FormData; token?: string } = {}): Promise<T> {
  const headers: Record<string, string> = {};
  if (options.json !== undefined) headers["Content-Type"] = "application/json";
  if (options.token) headers["X-Student-Token"] = options.token;
  const key = teacherKey();
  if (key) headers["X-Teacher-Key"] = key;
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      method: options.method ?? (options.json !== undefined || options.form ? "POST" : "GET"),
      headers,
      body: options.form ?? (options.json !== undefined ? JSON.stringify(options.json) : undefined),
    });
  } catch {
    throw new ApiError(0, "Can't reach the server. Check that it is running.");
  }
  if (!response.ok) {
    let message = `Request failed (${response.status}).`;
    try {
      const body = await response.json();
      if (typeof body.detail === "string") message = body.detail;
    } catch {
      /* keep the default */
    }
    throw new ApiError(response.status, message);
  }
  return response.json();
}

/** Fetch a file from the API (with the teacher key) and hand it to the browser as a download. */
export async function download(path: string, filename: string) {
  const key = teacherKey();
  const response = await fetch(`/api${path}`, { headers: key ? { "X-Teacher-Key": key } : {} });
  if (!response.ok) throw new ApiError(response.status, "Couldn't prepare the file.");
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

const images = new Map<string, Promise<string>>();

/** A picture from the API as a local URL (sent with the teacher key or the student's token). Cached per page load. */
export function image(path: string, token?: string): Promise<string> {
  const id = `${path}|${token ?? ""}`;
  if (!images.has(id)) {
    const headers: Record<string, string> = {};
    const key = teacherKey();
    if (key) headers["X-Teacher-Key"] = key;
    if (token) headers["X-Student-Token"] = token;
    const job = fetch(`/api${path}`, { headers }).then(async (response) => {
      if (!response.ok) throw new ApiError(response.status, "Couldn't load the slide.");
      return URL.createObjectURL(await response.blob());
    });
    job.catch(() => images.delete(id));
    images.set(id, job);
  }
  return images.get(id)!;
}

export interface Question {
  id: string;
  type: "mcq" | "short" | "code";
  source?: "quiz" | "assignment";
  prompt: string;
  options: string[];
  correct_index?: number;
  answer?: string;
  topic?: string;
  explanation?: string;
  target?: number;
  trap_index?: number;
}

export interface QuizStats {
  id: string;
  correct_rate: number;
  n: number;
  option_counts?: number[];
  wrong_answers?: { text: string; count: number; example?: string }[];
}

export interface Quiz {
  id: number;
  kind: "main" | "followup";
  round: number;
  title: string;
  status: "draft" | "open" | "closed";
  questions: Question[];
  submitted: number;
  expected: number;
  average: number | null;
  stats: QuizStats[] | null;
  audience: number[] | null;
}

export interface Slide {
  id: number;
  position: number;
  title: string;
  body: string;
  origin: "original" | "agent";
  misconception_id: number | null;
  added_round: number | null;
}

export interface RoundResult {
  round: number;
  approach: string;
  before: number;
  after: number;
  fixed: number;
  still: number;
  recovery: number;
  worked: boolean;
}

export interface Misconception {
  id: number;
  label: string;
  description: string;
  signals: { question_id: string; token: string; option?: number; text?: string; example?: string }[];
  analysis: { gap: string; slide_positions: number[]; finding: string; insert_before: number; fix_direction: string } | null;
  status: "open" | "resolved" | "escalated";
  history: RoundResult[];
  baseline: number;
  affected: number;
  active: { id: number; name: string }[];
  mastery: number;
}

export interface Proposal {
  id: number;
  round: number;
  misconception_id: number | null;
  kind: "slide" | "help" | "followup_quiz" | "reorder";
  title: string;
  payload: any;
  status: "pending" | "approved" | "rejected" | "revising";
  teacher_note: string | null;
  revision: number;
  edited: number;
}

export interface AgentEvent {
  id: number;
  ts: number;
  round: number;
  agent: string;
  kind: string;
  title: string;
  detail: string;
}

export interface RosterStudent {
  id: number;
  name: string;
  simulated: boolean;
  token: string;
  score: number | null;
  took_quiz: boolean;
  misconceptions: Record<string, "active" | "resolved">;
  practice_done: number;
  practice_total: number;
  practice_right: number;
  asked_tutor: number;
}

export interface Report {
  class_size: number;
  rounds: number;
  summary: string;
  items: { id: number; label: string; status: string; baseline: number; final: number; history: RoundResult[]; still: string[]; slide: { title: string; position: number } | null }[];
  struggling: { id: number; name: string; misconceptions: string[] }[];
}

export interface LessonView {
  deck: { ratio: number; own: boolean };
  lesson: { id: number; title: string; stage: string; round: number; busy: string | null; error: string | null; threshold: number; report: Report | null };
  course: { id: number; name: string; code: string };
  class_size: number;
  slides: Slide[];
  quizzes: Quiz[];
  misconceptions: Misconception[];
  proposals: Proposal[];
  events: AgentEvent[];
  students: RosterStudent[];
  memory: { id: number; kind: string; title: string; content: string; created: number; lesson_id: number }[];
  max_rounds: number;
  model: { name: string; live: number; replayed: number };
}

export const pct = (value: number) => `${Math.round(value * 100)}%`;
export const LETTERS = "ABCDEFGH";
export const approachName = (key: string) =>
  ({ rule_example: "Rule and example", worked_trace: "Step-by-step trace", analogy: "Analogy", contrast: "Side-by-side contrast", find_the_bug: "Find the bug", slide_only: "New slide only" })[key] ?? key.replace(/_/g, " ");
export const gapName = (key: string) =>
  ({ missing_explanation: "Never explained", too_shallow: "Explained too briefly", missing_example: "No example", bad_ordering: "Taught in the wrong order", ambiguous_wording: "Wording can be misread", not_in_material: "Not caused by the slides" })[key] ?? key;
