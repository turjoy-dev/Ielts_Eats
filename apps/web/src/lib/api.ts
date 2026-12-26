import { timeoutFor } from "@/lib/requestTimeout";
import { forgetSubmitKey, submitKey } from "@/lib/submitKey";

export const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000";

function extractErrorDetail(body: unknown, rawText: string, status: number): string {
  if (body && typeof body === "object") {
    const rec = body as Record<string, unknown>;
    const d = rec.detail;
    if (typeof d === "string" && d.trim()) {
      return d.trim();
    }
    if (Array.isArray(d)) {
      const parts = d
        .map((item) => {
          if (typeof item === "string") return item.trim();
          if (item && typeof item === "object") {
            const errObj = item as { loc?: unknown[]; msg?: unknown };
            const msg = typeof errObj.msg === "string" ? errObj.msg.trim() : "";
            const loc = Array.isArray(errObj.loc)
              ? errObj.loc
                  .filter((seg) => seg !== "body" && seg !== "query" && seg !== "path")
                  .map(String)
                  .join(".")
              : "";
            if (loc && msg) return `${loc}: ${msg}`;
            if (msg) return msg;
          }
          return "";
        })
        .filter(Boolean);
      if (parts.length > 0) return parts.join("; ");
    }
    if (d && typeof d === "object") {
      const dRec = d as Record<string, unknown>;
      if (typeof dRec.message === "string" && dRec.message.trim()) {
        return dRec.message.trim();
      }
      try {
        return JSON.stringify(d);
      } catch {
        // fall through
      }
    }
    if (typeof rec.error_detail === "string" && rec.error_detail.trim()) {
      return rec.error_detail.trim();
    }
    if (typeof rec.message === "string" && rec.message.trim()) {
      return rec.message.trim();
    }
  }
  const trimmed = rawText.trim();
  if (trimmed && !/^\s*(?:<!doctype|<html)\b/i.test(trimmed)) {
    return trimmed.length > 240 ? `${trimmed.slice(0, 240)}...` : trimmed;
  }
  return `Request failed (${status})`;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  let rawText: string;
  // Give up on a server that never answers, while still honouring the caller's own cancel.
  const giveUp = new AbortController();
  let timedOut = false;
  const timer = setTimeout(() => {
    timedOut = true;
    giveUp.abort();
  }, timeoutFor(path, init?.method));
  const cancel = () => giveUp.abort();
  if (init?.signal?.aborted) cancel();
  else init?.signal?.addEventListener("abort", cancel);
  try {
    res = await fetch(`${API_BASE}${path}`, {
      ...init,
      signal: giveUp.signal,
      headers: {
        ...(init?.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
        ...(init?.headers || {}),
      },
      cache: "no-store",
    });
    rawText = await res.text();
  } catch (err) {
    if (timedOut) {
      throw new Error("The server took too long to answer. Check that the app's window is still running, then try again.");
    }
    if (err instanceof DOMException && err.name === "AbortError") {
      throw err;
    }
    throw new Error(`Cannot reach IELTS Eats API (${API_BASE}). Ensure the local backend server is running.`);
  } finally {
    clearTimeout(timer);
    init?.signal?.removeEventListener("abort", cancel);
  }
  let parsed: unknown = null;
  if (rawText) {
    try {
      parsed = JSON.parse(rawText);
    } catch {
      parsed = null;
    }
  }
  if (!res.ok) {
    throw new Error(extractErrorDetail(parsed, rawText, res.status));
  }
  if (res.status === 204 || !rawText.trim()) {
    return undefined as T;
  }
  if (parsed === null) {
    throw new Error(`Invalid non-JSON response from server (${res.status})`);
  }
  return parsed as T;
}

/** Posts the learner's work so that a retry after a lost reply is not saved as a second attempt. */
async function submitOnce<T>(path: string, body: object, work: object = body): Promise<T> {
  const saved = await request<T>(path, {
    method: "POST",
    body: JSON.stringify(body),
    headers: { "Idempotency-Key": submitKey(path, work) },
  });
  forgetSubmitKey(path, work);
  return saved;
}

export interface HealthResponse {
  status: string;
  database: string;
  ollama: {
    online: boolean;
    base_url: string;
    models: string[];
    error: string | null;
  };
  whisper_local: {
    available: boolean;
    model_size: string;
    fallback: string;
  };
  tts: {
    mode: string;
    available: boolean;
  };
  active_provider?: AIProviderId;
  active_provider_label?: string;
  active_model: string;
  ai_ready?: boolean;
}

export type AIProviderId = "gemini" | "groq" | "openrouter" | "ollama";

export interface AIProviderConfig {
  id: AIProviderId;
  label: string;
  tagline: string;
  model: string;
  default_model: string;
  requires_api_key: boolean;
  has_api_key: boolean;
  masked_api_key: string | null;
  key_url: string | null;
  key_domain: string | null;
  presets: string[];
  base_url?: string;
}

export interface AISettingsResponse {
  active_provider: AIProviderId;
  active_provider_label: string;
  active_model: string;
  ollama_base_url: string;
  auto_failover_enabled: boolean;
  failover_order: AIProviderId[];
  providers: Record<AIProviderId, AIProviderConfig>;
}

export interface AISettingsTestResponse {
  ok: boolean;
  provider: string;
  model: string;
  latency_ms: number;
  error_detail: string | null;
  status_code?: number;
}

export interface FailoverChainProviderResult {
  provider: AIProviderId;
  provider_label: string;
  model: string;
  is_primary: boolean;
  configured: boolean;
  ok: boolean;
  status: "ready" | "error" | "not_configured";
  status_code: number;
  latency_ms: number;
  error_detail: string | null;
}

export interface FailoverChainTestResponse {
  auto_failover_enabled: boolean;
  active_provider: AIProviderId;
  failover_order: AIProviderId[];
  ready_providers: number;
  total_configured: number;
  results: FailoverChainProviderResult[];
}

export interface UserProfile {
  name: string;
  exam_type: "Academic" | "General";
  target_band: number;
  exam_date: string | null;
  ollama_model: string;
}

export interface DashboardResponse {
  profile: UserProfile;
  module_bands: {
    writing: number | null;
    speaking: number | null;
    reading: number | null;
    listening: number | null;
  };
  estimated_overall: number | null;
  counts: {
    writing: number;
    speaking: number;
    reading: number;
    listening: number;
  };
  study_plan: Array<{
    module: string;
    priority: string;
    title: string;
    reason: string;
    href: string;
  }>;
}

export type Task1VisualData =
  | {
      type: "line_graph";
      caption: string;
      unit?: string;
      x_labels: string[];
      series: Array<{ name: string; values: number[] }>;
    }
  | {
      type: "bar_chart";
      caption: string;
      unit?: string;
      categories: string[];
      series: Array<{ name: string; values: number[] }>;
    }
  | {
      type: "pie_chart";
      caption: string;
      charts: Array<{
        title: string;
        slices: Array<{ label: string; value: number }>;
      }>;
    }
  | {
      type: "table";
      caption: string;
      columns: string[];
      rows: string[][];
    }
  | {
      type: "process";
      caption: string;
      is_cycle?: boolean;
      steps: string[];
    }
  | {
      type: "map_comparison";
      caption: string;
      before_year: string;
      after_year: string;
      zones: Array<{
        position: string;
        before: string;
        after: string;
        x?: number;
        y?: number;
        category_before?: string;
        category_after?: string;
      }>;
    };

export interface WritingPrompt {
  id: number;
  slug: string;
  task_type: "TASK_1" | "TASK_2";
  exam_track: string;
  pool_type?: "full_mock" | "practice_bank";
  difficulty_tier?: "standard" | "hard_band9";
  category: string;
  title: string;
  prompt_text: string;
  chart_data: Task1VisualData | null;
  min_words: number;
  recommended_minutes: number;
}

export interface WritingMockSummary {
  mock_number: number;
  slug: string;
  title: string;
  exam_track: string;
  duration_minutes: number;
  pool_type?: "full_mock" | "practice_bank";
  difficulty_tier?: "standard" | "hard_band9";
  visual_type: "line_graph" | "bar_chart" | "pie_chart" | "table" | "process" | "map_comparison";
  task2_category: string;
  completed: boolean;
  attempts_count: number;
  best_band: number | null;
  task1_best_band: number | null;
  task2_best_band: number | null;
  task1: WritingPrompt;
  task2: WritingPrompt;
}

export interface WritingPairEvaluation {
  overall_band: number;
  task1_band: number;
  task2_band: number;
  formula: string;
  task1: WritingEvaluation;
  task2: WritingEvaluation;
}

export interface LineAnnotation {
  original_excerpt: string;
  issue_type: "grammar" | "lexical" | "coherence" | "task";
  explanation: string;
  suggested_fix: string;
  band9_alternative: string;
}

export interface WritingEvaluation {
  id: number;
  prompt_id: number;
  essay_text?: string;
  word_count: number;
  min_words?: number;
  under_length?: boolean;
  time_spent_seconds: number;
  scores: {
    task_achievement: number;
    coherence_cohesion: number;
    lexical_resource: number;
    grammatical_range: number;
    overall_band: number;
  };
  summary_feedback: string;
  paragraph_feedback?: string;
  strengths: string[];
  improvements: string[];
  annotations: Array<{
    original: string;
    issue: string;
    suggestion: string;
    category: string;
  }>;
  line_annotations?: LineAnnotation[];
  band8_rewrite: string;
  band9_model_rewrite?: string;
  model_used: string;
  provider_used?: string;
  provider_label?: string;
  evaluation_mode?: string;
  created_at: string;
}

export interface SpeakingTopic {
  id: number;
  mock_number?: number;
  slug: string;
  title: string;
  category: string;
  difficulty: string;
  pool_type?: "full_mock" | "practice_bank";
  difficulty_tier?: "standard" | "hard_band9";
  part1_questions: string[];
  part2_cue_card: {
    prompt: string;
    bullets: string[];
    rounding_off_questions?: string[];
    prep_seconds: number;
    speak_seconds: number;
  };
  part3_questions: string[];
  completed?: boolean;
  attempts_count?: number;
  best_band?: number | null;
}

export interface SpeakingTurnResult {
  id: number;
  session_id: number;
  part: number;
  question_text: string;
  transcript: string;
  metrics: {
    word_count: number;
    words_per_minute: number | null;
    filler_count: number;
    filler_breakdown: Record<string, number>;
    long_pause_count: number;
    max_pause_seconds: number;
    lexical_diversity_ratio: number;
    repetition_count: number;
    avg_word_confidence: number | null;
  };
  scores: {
    fluency_coherence: number;
    lexical_resource: number;
    grammatical_range: number;
    pronunciation_estimated: number;
    overall_band: number;
  };
  feedback: string;
  suggested_answer: string;
  band9_model_rewrite?: string;
  lexical_upgrades?: string[];
  grammar_corrections?: string[];
  line_annotations?: LineAnnotation[];
  pronunciation_note?: string;
  evaluation_mode?: string;
  provider_used?: string;
  provider_label?: string;
  model_used?: string;
  session_overall_band: number;
}

export type ReadingPoolType = "full_mock" | "practice_bank";
export type ReadingDifficultyTier = "standard" | "hard_band9";

export interface ReadingTestSummary {
  id: number;
  mock_number?: number;
  slug: string;
  title: string;
  exam_track: string;
  duration_minutes: number;
  pool_type?: ReadingPoolType;
  difficulty_tier?: ReadingDifficultyTier;
  passage_count: number;
  question_count: number;
  word_count?: number;
  best_band?: number | null;
  attempts_count?: number;
  completed?: boolean;
}

export interface ReadingTestDetail {
  id: number;
  slug: string;
  title: string;
  exam_track: string;
  duration_minutes: number;
  pool_type?: ReadingPoolType;
  difficulty_tier?: ReadingDifficultyTier;
  passages: Array<{
    id: string;
    title: string;
    paragraphs: Array<{ label: string; text: string }>;
    questions: Array<{
      number: number;
      type: string;
      prompt: string;
      options: string[];
    }>;
  }>;
}

export interface ObjectiveSubmitResult {
  id: number;
  test_id: number;
  correct_count: number;
  total_questions: number;
  band_score: number;
  /** False for one passage or part, which is practice. */
  counts_toward_band: boolean;
  results: Array<{
    number: number;
    section?: number;
    type: string;
    user_answer: string;
    accepted_answers: string[];
    is_correct: boolean;
    explanation: string;
  }>;
}

export type ListeningPoolType = "full_mock" | "practice_bank";
export type ListeningDifficultyTier = "standard" | "hard_band9";

export interface ListeningTestSummary {
  id: number;
  mock_number?: number;
  slug: string;
  title: string;
  duration_minutes: number;
  pool_type?: ListeningPoolType;
  difficulty_tier?: ListeningDifficultyTier;
  section_count: number;
  question_count: number;
  best_band?: number | null;
  attempts_count?: number;
  completed?: boolean;
}

export interface ListeningTestDetail {
  id: number;
  slug: string;
  title: string;
  duration_minutes: number;
  pool_type?: ListeningPoolType;
  difficulty_tier?: ListeningDifficultyTier;
  sections: Array<{
    part: number;
    title: string;
    context: string;
    script_turns: Array<{ speaker: string; text: string }>;
    questions: Array<{
      number: number;
      type: string;
      prompt: string;
      options: string[];
    }>;
  }>;
}

export interface AudioStatusResponse {
  neural_available: boolean;
  engine: "edge_tts" | "web_speech_fallback";
  voices: string[];
  cached_files: number;
  install_hint: string | null;
}

export interface ListeningAudioTurn {
  turn_index: number;
  speaker: string;
  voice: string;
  audio_url: string;
}

export interface ListeningAudioManifest {
  engine: "edge_tts" | "web_speech_fallback";
  reason: string | null;
  part_number: number;
  cached_hits?: number;
  synthesized_now?: number;
  turns: ListeningAudioTurn[];
}

export interface FactoryStats {
  writing: { total_prompts: number; task_1_count: number; task_2_count: number };
  speaking: { total_topics: number; part1_questions: number; part2_cue_cards: number; part3_questions: number };
  reading: { total_tests: number; full_40q_tests: number; total_passages: number; total_questions: number };
  listening: { total_tests: number; full_40q_tests: number; total_sections: number; total_questions: number };
  full_mock_exams_taken: number;
  mock_bundles_count?: number;
}

export interface ValidationReport {
  valid: boolean;
  errors: string[];
  warnings: string[];
  stats: Record<string, unknown>;
}

export interface OpenSourceBuildResult {
  id: number;
  bank_id: number;
  module: "reading" | "listening" | "writing" | "speaking";
  title: string;
  questions_imported: number;
  source_type: string;
  source_attribution: string;
  source_url?: string;
  fetched_at?: string;
  content_sha256?: string;
  difficulty: string;
  validation: ValidationReport;
}

export interface FileImportResult {
  preview_only: boolean;
  module: string;
  filename: string;
  validation: ValidationReport;
  parsed_preview: Record<string, unknown>;
  saved: OpenSourceBuildResult | null;
}

export interface QuestionBankItem {
  id: number;
  slug: string;
  app_db_id: number | null;
  module: "reading" | "listening" | "writing" | "speaking";
  title: string;
  exam_track?: string;
  pool_type?: "full_mock" | "practice_bank";
  difficulty_tier?: "standard" | "hard_band9";
  task_type?: string;
  category?: string;
  question_count?: number;
  source_type: "built_in" | "open_academic_api" | "user_import";
  source_attribution: string;
  source_url?: string;
  fetched_at?: string;
  content_sha256?: string;
  difficulty: string;
  validated: boolean;
  created_at: string;
}

export interface QuestionBankListResponse {
  reading?: QuestionBankItem[];
  listening?: QuestionBankItem[];
  writing?: QuestionBankItem[];
  speaking?: QuestionBankItem[];
}

export interface MockExamBundle {
  id: number;
  bundle_number: number;
  title: string;
  exam_track: "Academic" | "General";
  listening_test_id: number | null;
  reading_test_id: number | null;
  writing_prompt_id: number | null;
  speaking_set_id: number | null;
  listening_app_id: number | null;
  reading_app_id: number | null;
  writing_app_id: number | null;
  speaking_app_id: number | null;
  listening_title: string | null;
  reading_title: string | null;
  writing_title: string | null;
  speaking_title: string | null;
  listening_band: number | null;
  reading_band: number | null;
  writing_band: number | null;
  speaking_band: number | null;
  overall_band: number | null;
  /** Latest results on this mock's own tests. Present when it comes from the catalog. */
  own_bands?: DashboardResponse["module_bands"];
  status: string;
  created_at: string;
}

export interface MockExamCatalogSlot {
  mock_number: number;
  bundle_id: number | null;
  title: string;
  exam_track: "Academic" | "General";
  readiness: "ready" | "pending_shard";
  ready_modules: number;
  missing_modules: string[];
  status: string;
  listening_title: string | null;
  listening_app_id: number | null;
  reading_title: string | null;
  reading_app_id: number | null;
  writing_title: string | null;
  writing_app_id: number | null;
  writing_mock_number: number | null;
  speaking_title: string | null;
  speaking_app_id: number | null;
  listening_band: number | null;
  reading_band: number | null;
  writing_band: number | null;
  speaking_band: number | null;
  overall_band: number | null;
  /** Latest results on this mock's own tests. Present when it comes from the catalog. */
  own_bands?: DashboardResponse["module_bands"];
}

export interface MockExamCatalogResponse {
  total_slots: number;
  ready_count: number;
  completed_count: number;
  shard_counts: {
    listening: number;
    reading: number;
    writing: number;
    speaking: number;
  };
  practice_counts?: {
    listening: number;
    reading: number;
    writing: number;
    speaking: number;
  };
  slots: MockExamCatalogSlot[];
  custom_bundles: MockExamBundle[];
}

export interface FullMockExam {
  id: number;
  title: string;
  exam_track: string;
  status: string;
  listening_band: number | null;
  reading_band: number | null;
  writing_band: number | null;
  speaking_band: number | null;
  overall_band: number | null;
  created_at: string;
}

export interface VocabProgress {
  status: "new" | "learning" | "review" | "mastered";
  ease_factor: number;
  interval_days: number;
  repetitions: number;
  lapses: number;
  next_review_at: string | null;
  last_recall_score: number | null;
}

export interface VocabItem {
  id: number;
  entry_type: "word" | "phrase";
  term: string;
  term_normalized: string;
  ipa: string;
  pos: string;
  band_level: "Band 8" | "Band 8.5" | "Band 9";
  module_focus: "writing" | "speaking" | "both";
  topic: string;
  en_meaning: string;
  bn_meaning: string;
  band6_equivalent: string;
  collocations: string[];
  writing_example: string;
  speaking_example: string;
  cloze_sentence: string;
  distractors: string[];
  progress: VocabProgress;
}

export interface VocabStats {
  total_items: number;
  words_count: number;
  phrases_count: number;
  target_words: number;
  target_phrases: number;
  mastered_count: number;
  learning_count: number;
  due_reviews: number;
  tests_taken: number;
  active_streak_days: number;
  topics: Array<{ topic: string; entry_type: "word" | "phrase"; count: number }>;
}

export interface VocabTestQuestion {
  question_number: number;
  vocab_id: number;
  question_mode: "cloze" | "band_upgrade" | "bn_to_en";
  topic: string;
  band_level: string;
  prompt: string;
  hint: string;
  options: string[];
}

export interface VocabTestGenerated {
  mode: string;
  topic: string;
  total_questions: number;
  questions: VocabTestQuestion[];
}

export interface VocabTestSubmitResult {
  session_id: string;
  mode: string;
  topic: string;
  total_questions: number;
  correct_count: number;
  band_estimate: number;
  missed_vocab_ids: number[];
  results: Array<{
    vocab_id: number;
    term: string;
    selected_answer: string;
    is_correct: boolean;
    ipa: string;
    bn_meaning: string;
    en_meaning: string;
    band6_equivalent: string;
    writing_example: string;
    collocations: string[];
  }>;
  created_at: string;
}

export interface VocabActiveCheckResult {
  evaluation_mode: string;
  provider_used?: string;
  provider_label?: string;
  model_used?: string;
  term_used: boolean;
  matched_collocations: string[];
  word_count: number;
  estimated_usage_band: number;
  strengths: string[];
  issues: string[];
  band9_polish: string;
  bn_tip: string;
}

export interface VocabCoursePlan {
  id: number;
  user_id: string;
  target_ielts_band: number;
  duration_days: number;
  target_total_words: number;
  words_per_day: number;
  available_in_db: number;
  assigned_total_words: number;
  assigned_per_day_avg: number;
  remaining_shards_needed: number;
  start_date: string;
  current_day: number;
  status: string;
  created_at: string;
}

export interface VocabCourseScheduleDay {
  day_number: number;
  calendar_date: string;
  stage1_new_words_count: number;
  stage1_learned_count: number;
  stage2_cloze_ready: boolean;
  stage2_cloze_best_score: number | null;
  stage2_cloze_attempts: number;
  stage3_day3_source_day: number | null;
  stage3_day3_words_count: number;
  stage3_day3_best_band: number | null;
  stage4_day7_source_day: number | null;
  stage4_day7_words_count: number;
  stage4_day7_best_band: number | null;
}

export interface VocabCourseOverview {
  has_active_plan: boolean;
  available_in_db: number;
  plan: VocabCoursePlan | null;
  schedule: VocabCourseScheduleDay[];
  summary: {
    assigned_total_words: number;
    learned_words: number;
    day1_mastered_words: number;
    day3_reviewed_words: number;
    day7_reviewed_words: number;
    cloze_sets_completed: number;
    paragraphs_evaluated: number;
  };
}

export interface VocabCourseWordCard {
  vocab_id: number;
  day_number: number | null;
  term: string;
  entry_type: "word" | "phrase";
  ipa: string;
  pos: string;
  band_level: string;
  module_focus: string;
  topic: string;
  en_meaning: string;
  bn_meaning: string;
  band6_equivalent: string;
  collocations: string[];
  writing_example: string;
  speaking_example: string;
  learned_at: string | null;
  learned: boolean;
  day1_mastered: boolean;
  day3_reviewed: boolean;
  day7_reviewed: boolean;
  cloze_missed_count: number;
  priority_missed?: boolean;
}

export interface VocabCourseDayDetail {
  plan_id: number;
  day_number: number;
  total_words: number;
  learned_count: number;
  words: VocabCourseWordCard[];
  day3_source_day: number | null;
  day7_source_day: number | null;
  latest_cloze: {
    id: number;
    set_count: number;
    score_0_100: number | null;
    status: string;
    generation_mode: string;
    created_at: string;
    submitted_at: string | null;
  } | null;
}

export interface VocabCourseClozeGenerated {
  cloze_set_id: number;
  plan_id: number;
  day_number: number;
  set_count: number;
  total_blanks: number;
  optionless: boolean;
  generation_mode: string;
  paragraphs: Array<{
    paragraph_index: number;
    text: string;
    blank_indices: number[];
  }>;
  blanks: Array<{
    index: number;
    pos: string | null;
  }>;
  created_at: string;
}

export interface VocabCourseClozeResult {
  cloze_set_id: number;
  day_number: number;
  total_blanks: number;
  correct_count: number;
  score_0_100: number;
  missed_vocab_ids: number[];
  results: Array<{
    index: number;
    vocab_id: number;
    user_answer: string;
    is_correct: boolean;
    expected_term: string;
    pos: string;
    en_meaning: string;
    bn_meaning: string;
    collocations: string[];
  }>;
  submitted_at: string;
}

export interface VocabCourseReviewQueue {
  plan_id: number;
  day_number: number;
  day3: {
    due: boolean;
    source_day: number | null;
    total_words: number;
    priority_missed_count: number;
    words: VocabCourseWordCard[];
  };
  day7: {
    due: boolean;
    source_day: number | null;
    total_words: number;
    priority_missed_count: number;
    words: VocabCourseWordCard[];
  };
}

export type ScalerJobType =
  | "vocab_shards"
  | "listening_mocks"
  | "reading_mocks"
  | "writing_mocks";

export type ScalerProviderOverride = "auto" | "gemini" | "groq" | "openrouter" | "ollama";

export type ScalerJobState = "idle" | "running" | "completed" | "cancelled" | "failed";

export interface ScalerStatusResponse {
  state: ScalerJobState;
  job_type: ScalerJobType | null;
  count: number | null;
  provider_override: ScalerProviderOverride;
  effective_provider: string | null;
  command: string[];
  started_at: string | null;
  finished_at: string | null;
  elapsed_sec: number;
  exit_code: number | null;
  last_error: string | null;
  logs: string[];
  inventory: {
    vocab: {
      current: number;
      target: number;
      phrases_current: number;
      phrases_target: number;
      completed_topics: number;
      total_topics: number;
      pending_topics: string[];
      checkpoint_words: number;
      complete: boolean;
    };
    listening: {
      current: number;
      target: number;
      remaining: number;
      practice_bank_current: number;
      practice_bank_target: number;
      complete: boolean;
    };
    reading: {
      current: number;
      target: number;
      remaining: number;
      practice_bank_current: number;
      practice_bank_target: number;
      complete: boolean;
    };
    writing: {
      current: number;
      target: number;
      remaining: number;
      practice_bank_current?: number;
      practice_bank_target?: number;
      complete: boolean;
    };
    speaking: {
      current: number;
      target: number;
      remaining: number;
      complete: boolean;
    };
  };
  ai: {
    active_provider: string;
    active_provider_label: string;
    active_model: string;
    auto_failover_enabled: boolean;
    failover_order: string[];
    configured_cloud_providers: string[];
  };
}

export interface VocabCourseParagraphEvaluation {
  submission_id: number;
  plan_id: number | null;
  day_number: number;
  review_cycle: "day3" | "day7";
  word_count: number;
  overall_score_0_100: number;
  estimated_band: number;
  grammar_score: number;
  grammar_score_0_100: number;
  lexical_score_0_100: number;
  word_usage_results: Array<{
    vocab_id: number;
    term: string;
    bn_meaning: string;
    status: "correct" | "misused" | "missing";
    why_wrong_or_right: string;
    correct_usage_example: string;
  }>;
  grammar_corrections: Array<{
    original: string;
    corrected: string;
    rule_explanation: string;
  }>;
  band9_rewrite: string;
  bangla_coach_tip: string;
  evaluation_mode: string;
  provider_used: string;
  provider_label: string;
  model_used: string;
  created_at: string;
}

export interface AnalyticsModuleStats {
  attempts: number;
  average_band: number | null;
  best_band: number | null;
  latest_band: number | null;
  criteria_averages: Record<string, number>;
}

export interface AnalyticsOverview {
  overall_band: number | null;
  target_band: number;
  total_attempts: number;
  band_trend: Array<{
    timestamp: string;
    date: string;
    module: "reading" | "listening" | "writing" | "speaking";
    band: number;
    label: string;
    detail: string;
    report_id: number | null;
    href: string;
  }>;
  modules: Record<"reading" | "listening" | "writing" | "speaking", AnalyticsModuleStats>;
  weakest_area: {
    module: string;
    criterion: string;
    current_band: number | null;
    gap_to_target: number | null;
    recommendation: string;
    href: string;
  };
  streak: {
    current_streak_days: number;
    active_days_total: number;
    today_completed_sessions: number;
    today_minutes_est: number;
    daily_goal_sessions: number;
    daily_goal_minutes: number;
    goal_progress_pct: number;
  };
  vocab: {
    total_items: number;
    mastered_count: number;
    learning_count: number;
    due_reviews: number;
    tests_taken: number;
  };
  recent_activity: Array<{
    timestamp: string;
    date: string;
    module: "reading" | "listening" | "writing" | "speaking";
    /** Null for part practice. */
    band: number | null;
    label: string;
    detail: string;
    report_id: number | null;
    href: string;
  }>;
}

export interface ReportHistoryItem {
  id: number;
  module: "writing" | "speaking";
  title: string;
  task_label: string;
  overall_band: number;
  word_count: number;
  model_used: string;
  created_at: string;
}

export interface ReportDetail {
  id: number;
  module: "writing" | "speaking";
  prompt_id?: number;
  exam_track?: string;
  session_id?: number;
  topic_id?: number | null;
  title: string;
  prompt_text: string;
  task_type?: string;
  part?: number;
  submitted_text: string;
  word_count: number;
  min_words?: number;
  under_length?: boolean;
  time_spent_seconds?: number;
  metrics?: Record<string, unknown>;
  scores: Record<string, number>;
  session_overall_band?: number;
  summary_feedback: string;
  strengths?: string[];
  improvements?: string[];
  annotations?: WritingEvaluation["annotations"];
  lexical_upgrades?: string[];
  grammar_corrections?: string[];
  pronunciation_note?: string;
  line_annotations: LineAnnotation[];
  band9_model_rewrite: string;
  model_used: string;
  provider_used?: string;
  provider_label?: string;
  evaluation_mode?: string;
  created_at: string;
}

export interface PlannerProfile {
  target_band: number;
  exam_date: string | null;
  daily_minutes: number;
  daily_goal_sessions: number;
  days_until_exam: number | null;
}

export interface PlannerTaskItem {
  id: number;
  week_number: number;
  phase: string;
  scheduled_date: string;
  module: string;
  title: string;
  description: string;
  href: string;
  duration_minutes: number;
  completed: boolean;
  completed_at: string | null;
}

export interface PlannerTodayResponse {
  profile: PlannerProfile;
  has_roadmap: boolean;
  due_vocab_cards: number;
  today_date: string;
  today_tasks: PlannerTaskItem[];
  roadmap_weeks: Array<{
    week_number: number;
    phase: string;
    completed_count: number;
    total_count: number;
    tasks: PlannerTaskItem[];
  }>;
  overall_progress: {
    completed: number;
    total: number;
    pct: number;
  };
}

export interface PhaseModuleProgress {
  module: "writing" | "speaking" | "reading" | "listening" | "vocabulary";
  label: string;
  href: string;
  is_focus: boolean;
  weekly_prescribed: number;
  weekly_completed: number;
  phase_prescribed: number;
  phase_completed: number;
  pct: number;
}

export interface StudyPhaseItem {
  id: number;
  phase_number: number;
  phase_code: string;
  title: string;
  start_date: string;
  end_date: string;
  days_elapsed: number;
  current_week: number;
  focus_modules: string[];
  weekly_quotas: Record<string, number>;
  coach_note: string;
  status: "active" | "checkpoint_due" | "completed";
  completion_pct: number;
  phase_completed_sessions: number;
  phase_prescribed_sessions: number;
  checkpoint_due: boolean;
  module_progress: PhaseModuleProgress[];
}

export interface CheckpointHistoryItem {
  id: number;
  phase_id: number | null;
  checkpoint_type: "diagnostic" | "phase_checkpoint";
  label: string;
  listening_band: number;
  reading_band: number;
  writing_band: number;
  speaking_band: number;
  overall_band: number;
  delta_vs_baseline: Record<string, number>;
  created_at: string | null;
}

export interface PhasedOverviewResponse {
  target_band: number;
  diagnostic_status: "pending" | "completed";
  module_completion: {
    listening: boolean;
    reading: boolean;
    writing: boolean;
    speaking: boolean;
  };
  baseline_bands: {
    listening: number | null;
    reading: number | null;
    writing: number | null;
    speaking: number | null;
    overall: number | null;
  };
  current_bands: {
    listening: number | null;
    reading: number | null;
    writing: number | null;
    speaking: number | null;
    overall: number | null;
  };
  band_gaps: {
    listening: number | null;
    reading: number | null;
    writing: number | null;
    speaking: number | null;
  };
  overall_gap: number | null;
  active_phase: StudyPhaseItem | null;
  phases: StudyPhaseItem[];
  checkpoint_gate: {
    status: "not_started" | "in_progress" | "due_now";
    reason: string;
    active_phase_id: number | null;
    active_phase_code: string | null;
  };
  progress_history: CheckpointHistoryItem[];
}

export interface CheckpointRecordResponse {
  recorded_checkpoint: {
    id: number;
    phase_id: number | null;
    checkpoint_type: "diagnostic" | "phase_checkpoint";
    listening_band: number;
    reading_band: number;
    writing_band: number;
    speaking_band: number;
    overall_band: number;
    delta_vs_baseline: Record<string, number>;
    created_at: string | null;
  };
  recalibrated_phase: StudyPhaseItem | null;
  overview: PhasedOverviewResponse;
}

export type MistakeModule = "reading" | "listening" | "writing" | "speaking" | "vocabulary";

export interface MistakeItem {
  mistake_key: string;
  module: MistakeModule;
  error_type: string;
  error_label: string;
  title: string;
  context_label: string;
  question_number: number | null;
  question_type: string;
  prompt: string;
  options: string[];
  user_answer: string;
  accepted_answers: string[];
  explanation: string;
  original_excerpt: string | null;
  suggested_fix: string | null;
  band9_alternative: string | null;
  term: string | null;
  bn_meaning: string | null;
  en_meaning: string | null;
  collocations: string[];
  retryable: boolean;
  resolved: boolean;
  resolved_at: string | null;
  retry_attempts: number;
  practice_href: string;
  created_at: string | null;
}

export interface MistakePatternStat {
  module: MistakeModule;
  error_type: string;
  label: string;
  count: number;
}

export interface MistakesListResponse {
  total_mistakes: number;
  total_open: number;
  total_resolved: number;
  counts_by_module: Record<MistakeModule, number>;
  resolved_counts_by_module: Record<MistakeModule, number>;
  top_weak_patterns: MistakePatternStat[];
  available_error_types: string[];
  /** How many match the current filters; `items` may hold only the first page of them. */
  total_filtered: number;
  filters: {
    module: string;
    error_type: string | null;
    status: "open" | "resolved" | "all";
  };
  items: MistakeItem[];
}

export interface MistakeRetryResponse {
  mistake_key: string;
  module: MistakeModule;
  user_answer: string;
  is_correct: boolean;
  resolved: boolean;
  resolved_at: string | null;
  retry_attempts: number;
  accepted_answers: string[];
  explanation: string;
  band9_alternative: string | null;
}

export interface MistakeResolveResponse {
  mistake_key: string;
  module: MistakeModule;
  resolved: boolean;
  resolved_at: string | null;
  retry_attempts: number;
}

export interface BackupDatabaseInfo {
  exists: boolean;
  size_bytes: number;
  integrity_ok: boolean;
  missing_tables?: string[];
  row_counts: Record<string, number>;
}

export interface LocalBackupFileEntry {
  filename: string;
  size_bytes: number;
  modified_at_utc: string;
}

export interface BackupStatusResponse {
  app: string;
  format_version: number;
  privacy_note: string;
  total_size_bytes: number;
  databases: Record<string, BackupDatabaseInfo>;
  local_backups_count: number;
  latest_local_backup: LocalBackupFileEntry | null;
  recent_local_backups: LocalBackupFileEntry[];
}

export interface BackupRestoreComparisonEntry {
  current_size_bytes: number;
  incoming_size_bytes: number;
  current_row_counts: Record<string, number>;
  incoming_row_counts: Record<string, number>;
  sha256: string;
  integrity_ok: boolean;
}

export interface BackupRestoreResponse {
  restored: boolean;
  preview_only: boolean;
  checksums_verified: boolean;
  integrity_verified: boolean;
  safety_backup_file?: string | null;
  manifest: {
    app: string;
    format_version: number;
    created_at_utc: string | null;
    excludes_secrets: boolean;
  };
  comparison: Record<string, BackupRestoreComparisonEntry>;
  summary?: BackupStatusResponse;
}

export const api = {
  getHealth: () => request<HealthResponse>("/api/health"),
  getAISettings: () => request<AISettingsResponse>("/api/settings/ai"),
  updateAISettings: (payload: {
    provider?: AIProviderId;
    model?: string;
    api_key?: string;
    ollama_base_url?: string;
    clear_api_key?: boolean;
    auto_failover_enabled?: boolean;
    failover_order?: AIProviderId[];
  }) =>
    request<AISettingsResponse>("/api/settings/ai", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  testAIFailoverChain: () =>
    request<FailoverChainTestResponse>("/api/settings/ai/test-chain", {
      method: "POST",
    }),
  testAISettings: async (payload?: {
    provider?: AIProviderId;
    model?: string;
    api_key?: string;
    ollama_base_url?: string;
  }): Promise<AISettingsTestResponse> => {
    let res: Response;
    try {
      res = await fetch(`${API_BASE}/api/settings/ai/test`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload || {}),
        cache: "no-store",
      });
    } catch {
      return {
        ok: false,
        provider: payload?.provider || "unknown",
        model: payload?.model || "",
        latency_ms: 0,
        error_detail: `Cannot reach IELTS Eats API (${API_BASE}). Ensure the local backend server is running.`,
        status_code: 503,
      };
    }
    const rawText = await res.text();
    let parsed: unknown = null;
    if (rawText) {
      try {
        parsed = JSON.parse(rawText);
      } catch {
        parsed = null;
      }
    }
    const body = (parsed && typeof parsed === "object" ? parsed : {}) as Partial<AISettingsTestResponse> & {
      detail?: unknown;
    };
    const errorDetail =
      typeof body.error_detail === "string" && body.error_detail.trim()
        ? body.error_detail.trim()
        : res.ok && body.ok
        ? null
        : extractErrorDetail(parsed, rawText, res.status);
    return {
      ok: Boolean(body.ok && res.ok),
      provider: typeof body.provider === "string" ? body.provider : payload?.provider || "unknown",
      model: typeof body.model === "string" ? body.model : payload?.model || "",
      latency_ms: typeof body.latency_ms === "number" ? body.latency_ms : 0,
      error_detail: errorDetail,
      status_code: res.status,
    };
  },
  getProfile: () => request<UserProfile>("/api/profile"),
  updateProfile: (data: Partial<UserProfile>) =>
    request<UserProfile>("/api/profile", { method: "PUT", body: JSON.stringify(data) }),
  getDashboard: () => request<DashboardResponse>("/api/dashboard"),
  getWritingPrompts: (pool?: "full_mock" | "practice_bank" | "all") =>
    request<WritingPrompt[]>(
      pool ? `/api/writing/prompts?pool=${encodeURIComponent(pool)}` : "/api/writing/prompts"
    ),
  getWritingMocks: (pool: "full_mock" | "practice_bank" | "all" = "full_mock") =>
    request<WritingMockSummary[]>(`/api/writing/mocks?pool=${encodeURIComponent(pool)}`),
  evaluateWriting: (payload: { prompt_id: number; essay_text: string; time_spent_seconds: number }) =>
    submitOnce<WritingEvaluation>("/api/writing/evaluate", payload, { ...payload, time_spent_seconds: 0 }),
  evaluateWritingPair: (payload: {
    task1_prompt_id: number;
    task1_essay: string;
    task2_prompt_id: number;
    task2_essay: string;
    time_spent_seconds: number;
  }) =>
    submitOnce<WritingPairEvaluation>("/api/writing/evaluate-pair", payload, { ...payload, time_spent_seconds: 0 }),
  getWritingSubmissions: () => request<Array<{ id: number; prompt_title: string; task_type: string; word_count: number; overall_band: number; created_at: string }>>("/api/writing/submissions"),
  getSpeakingTopics: (pool?: "full_mock" | "practice_bank" | "all") =>
    request<SpeakingTopic[]>(
      pool ? `/api/speaking/topics?pool=${encodeURIComponent(pool)}` : "/api/speaking/topics"
    ),
  startSpeakingSession: (topic_id: number) =>
    request<{ id: number; topic_id: number; status: string }>("/api/speaking/sessions", {
      method: "POST",
      body: JSON.stringify({ topic_id }),
    }),
  submitSpeakingTurn: (
    sessionId: number,
    payload: {
      part: number;
      question_text: string;
      transcript: string;
      duration_seconds?: number | null;
      input_mode: "audio" | "text";
    }
  ) =>
    submitOnce<SpeakingTurnResult>(`/api/speaking/sessions/${sessionId}/turns`, payload, {
      ...payload,
      duration_seconds: null,
    }),
  getReadingTests: (pool?: ReadingPoolType | "all") =>
    request<ReadingTestSummary[]>(
      pool ? `/api/reading/tests?pool=${encodeURIComponent(pool)}` : "/api/reading/tests"
    ),
  getReadingTest: (id: number) => request<ReadingTestDetail>(`/api/reading/tests/${id}`),
  submitReadingTest: (
    id: number,
    answers: Record<string, string>,
    time_spent_seconds: number,
    part_index?: number | null
  ) =>
    submitOnce<ObjectiveSubmitResult>(
      `/api/reading/tests/${id}/submit`,
      { answers, time_spent_seconds, part_index: part_index ?? null },
      { answers, part_index: part_index ?? null }
    ),
  getListeningTests: (pool?: ListeningPoolType | "all") =>
    request<ListeningTestSummary[]>(
      pool ? `/api/listening/tests?pool=${encodeURIComponent(pool)}` : "/api/listening/tests"
    ),
  getListeningTest: (id: number) => request<ListeningTestDetail>(`/api/listening/tests/${id}`),
  getAudioStatus: () => request<AudioStatusResponse>("/api/audio/status"),
  getListeningPartAudioManifest: (testId: number, partNumber: number) =>
    request<ListeningAudioManifest>(`/api/listening/${testId}/part/${partNumber}/audio-manifest`, {
      method: "POST",
    }),
  resolveAudioUrl: (audioUrl: string) =>
    audioUrl.startsWith("http://") || audioUrl.startsWith("https://") ? audioUrl : `${API_BASE}${audioUrl}`,
  submitListeningTest: (
    id: number,
    answers: Record<string, string>,
    time_spent_seconds: number,
    part_index?: number | null
  ) =>
    submitOnce<ObjectiveSubmitResult>(
      `/api/listening/tests/${id}/submit`,
      { answers, time_spent_seconds, part_index: part_index ?? null },
      { answers, part_index: part_index ?? null }
    ),
  getFactoryStats: () => request<FactoryStats>("/api/factory/stats"),
  importFactoryContent: (module: "reading" | "listening" | "writing" | "speaking", data: Record<string, unknown>) =>
    request<{ id: number; module: string; title: string; questions_imported: number }>("/api/factory/import", {
      method: "POST",
      body: JSON.stringify({ module, data }),
    }),
  generateFactoryContent: (module: "reading" | "listening" | "writing" | "speaking", theme: string) =>
    request<{ id: number; module: string; title: string; questions_imported: number }>("/api/factory/generate", {
      method: "POST",
      body: JSON.stringify({ module, theme }),
    }),
  buildFromOpenSource: (payload: {
    module: "reading" | "listening" | "writing" | "speaking";
    topic: string;
    source?: "auto" | "wikipedia" | "arxiv" | "worldbank";
    difficulty?: "Band 7-8" | "Band 8-9";
    writing_task_type?: "TASK_1" | "TASK_2";
    listening_section_part?: number;
  }) =>
    request<OpenSourceBuildResult>("/api/factory/build-from-open-source", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  importLocalFile: async (payload: {
    module: "reading" | "listening" | "writing" | "speaking";
    file: File;
    title?: string;
    difficulty?: "Band 7-8" | "Band 8-9";
    preview_only?: boolean;
  }): Promise<FileImportResult> => {
    const fd = new FormData();
    fd.append("module", payload.module);
    if (payload.title) fd.append("title", payload.title);
    fd.append("difficulty", payload.difficulty || "Band 7-8");
    fd.append("preview_only", String(Boolean(payload.preview_only)));
    fd.append("file", payload.file);
    return request<FileImportResult>("/api/factory/import-file", {
      method: "POST",
      body: fd,
    });
  },
  getQuestionBankItems: (module: "all" | "reading" | "listening" | "writing" | "speaking" = "all") =>
    request<QuestionBankListResponse>(`/api/question-bank/items?module=${encodeURIComponent(module)}`),
  deleteQuestionBankItem: (module: string, itemId: number) =>
    request<{ deleted_id: number; title: string }>(
      `/api/question-bank/items/${encodeURIComponent(module)}/${itemId}`,
      {
        method: "DELETE",
      }
    ),
  getMockBundles: () => request<MockExamBundle[]>("/api/mock-bundles"),
  getMockBundleCatalog: () => request<MockExamCatalogResponse>("/api/mock-bundles/catalog"),
  createMockBundle: (payload: {
    title?: string;
    exam_track?: "Academic" | "General";
    listening_test_id?: number | null;
    reading_test_id?: number | null;
    writing_prompt_id?: number | null;
    speaking_set_id?: number | null;
  }) =>
    request<MockExamBundle>("/api/mock-bundles", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateMockBundleScores: (
    bundleId: number,
    payload: {
      listening_band?: number | null;
      reading_band?: number | null;
      writing_band?: number | null;
      speaking_band?: number | null;
    }
  ) =>
    request<MockExamBundle>(`/api/mock-bundles/${bundleId}/scores`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  deleteMockBundle: (bundleId: number) =>
    request<{ deleted_id: number; title: string }>(`/api/mock-bundles/${bundleId}`, {
      method: "DELETE",
    }),
  getFullMockExams: () => request<FullMockExam[]>("/api/mock-exams"),
  createFullMockExam: (payload: {
    title: string;
    exam_track: "Academic" | "General";
    listening_band?: number | null;
    reading_band?: number | null;
    writing_band?: number | null;
    speaking_band?: number | null;
  }) => submitOnce<FullMockExam>("/api/mock-exams", payload),
  getVocabStats: () => request<VocabStats>("/api/vocab/stats"),
  getVocabItems: (params: {
    entry_type?: string;
    topic?: string;
    module_focus?: string;
    status?: string;
    q?: string;
    page?: number;
    page_size?: number;
  }) => {
    const sp = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== "" && v !== "all") sp.set(k, String(v));
    });
    const qs = sp.toString();
    return request<{ total: number; page: number; page_size: number; items: VocabItem[] }>(
      `/api/vocab/items${qs ? `?${qs}` : ""}`
    );
  },
  getVocabDue: (params?: { limit?: number; topic?: string; entry_type?: string }) => {
    const sp = new URLSearchParams();
    if (params?.limit) sp.set("limit", String(params.limit));
    if (params?.topic && params.topic !== "all") sp.set("topic", params.topic);
    if (params?.entry_type && params.entry_type !== "all") sp.set("entry_type", params.entry_type);
    const qs = sp.toString();
    return request<{ count: number; items: VocabItem[] }>(`/api/vocab/due${qs ? `?${qs}` : ""}`);
  },
  reviewVocab: (vocab_id: number, quality: number) =>
    request<VocabProgress & { vocab_id: number; term: string }>("/api/vocab/review", {
      method: "POST",
      body: JSON.stringify({ vocab_id, quality }),
    }),
  enqueueVocab: (vocab_ids: number[]) =>
    request<{ enqueued: number }>("/api/vocab/enqueue", {
      method: "POST",
      body: JSON.stringify({ vocab_ids }),
    }),
  generateVocabTest: (payload: {
    entry_type?: "word" | "phrase" | null;
    topic?: string;
    module_focus?: "writing" | "speaking" | "both" | null;
    mode: "cloze" | "band_upgrade" | "bn_to_en" | "mixed";
    count: number;
  }) =>
    request<VocabTestGenerated>("/api/vocab/test/generate", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  submitVocabTest: (payload: {
    mode: "cloze" | "band_upgrade" | "bn_to_en" | "mixed";
    topic: string;
    answers: Array<{ vocab_id: number; selected_answer: string }>;
  }) =>
    submitOnce<VocabTestSubmitResult>("/api/vocab/test/submit", payload),
  activeCheckVocab: (vocab_id: number, user_sentence: string) =>
    request<VocabActiveCheckResult>("/api/vocab/active-check", {
      method: "POST",
      body: JSON.stringify({ vocab_id, user_sentence }),
    }),
  getAnalyticsOverview: () => request<AnalyticsOverview>("/api/analytics/overview"),
  updateAnalyticsGoal: (payload: {
    daily_goal_sessions?: number;
    daily_minutes?: number;
    target_band?: number;
    exam_date?: string | null;
  }) =>
    request<Omit<PlannerProfile, "days_until_exam">>("/api/analytics/goal", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  getReportsHistory: (module: "all" | "writing" | "speaking" = "all", limit = 30) =>
    request<ReportHistoryItem[]>(`/api/reports/history?module=${encodeURIComponent(module)}&limit=${limit}`),
  getReportDetail: (module: "writing" | "speaking", id: number) =>
    request<ReportDetail>(`/api/reports/${encodeURIComponent(module)}/${id}`),
  getPlannerProfile: () => request<PlannerProfile>("/api/planner/profile"),
  updatePlannerProfile: (payload: {
    target_band?: number;
    exam_date?: string | null;
    daily_minutes?: number;
    daily_goal_sessions?: number;
  }) =>
    request<PlannerProfile>("/api/planner/profile", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  generatePlannerRoadmap: () =>
    request<PlannerTodayResponse>("/api/planner/generate", { method: "POST" }),
  getPlannerToday: () => request<PlannerTodayResponse>("/api/planner/today"),
  togglePlannerTask: (taskId: number) =>
    request<PlannerTaskItem>(`/api/planner/tasks/${taskId}/toggle`, { method: "POST" }),
  getPhasedOverview: () => request<PhasedOverviewResponse>("/api/planner/phased-overview"),
  generatePhasedPlan: () =>
    request<PhasedOverviewResponse>("/api/planner/generate-phased-plan", { method: "POST" }),
  recordPhaseCheckpoint: (payload: {
    listening_band: number;
    reading_band: number;
    writing_band: number;
    speaking_band: number;
    checkpoint_type?: "diagnostic" | "phase_checkpoint";
  }) =>
    submitOnce<CheckpointRecordResponse>("/api/planner/checkpoint/record", payload),
  getMistakes: (
    params?: {
      module?: "all" | MistakeModule;
      error_type?: string | null;
      status?: "open" | "resolved" | "all";
      limit?: number;
    },
    signal?: AbortSignal
  ) => {
    const sp = new URLSearchParams();
    if (params?.limit) sp.set("limit", String(params.limit));
    if (params?.module && params.module !== "all") sp.set("module", params.module);
    if (params?.error_type) sp.set("error_type", params.error_type);
    if (params?.status) sp.set("status", params.status);
    const qs = sp.toString();
    return request<MistakesListResponse>(`/api/mistakes${qs ? `?${qs}` : ""}`, signal ? { signal } : undefined);
  },
  retryMistake: (mistakeKey: string, user_answer: string) =>
    request<MistakeRetryResponse>(`/api/mistakes/${encodeURIComponent(mistakeKey)}/retry`, {
      method: "POST",
      body: JSON.stringify({ user_answer }),
    }),
  resolveMistake: (mistakeKey: string, resolved?: boolean) =>
    request<MistakeResolveResponse>(`/api/mistakes/${encodeURIComponent(mistakeKey)}/resolve`, {
      method: "POST",
      body: JSON.stringify(resolved === undefined ? {} : { resolved }),
    }),
  getBackupStatus: () => request<BackupStatusResponse>("/api/backup/status"),
  downloadBackupZip: async (): Promise<{ blob: Blob; filename: string }> => {
    let res: Response;
    try {
      res = await fetch(`${API_BASE}/api/backup/download`, {
        method: "GET",
        cache: "no-store",
      });
    } catch {
      throw new Error(`Cannot reach IELTS Eats API (${API_BASE}). Ensure the local backend server is running.`);
    }
    if (!res.ok) {
      const rawText = await res.text();
      let parsed: unknown = null;
      if (rawText) {
        try {
          parsed = JSON.parse(rawText);
        } catch {
          parsed = null;
        }
      }
      throw new Error(extractErrorDetail(parsed, rawText, res.status));
    }
    const cd = res.headers.get("content-disposition") || "";
    const match = cd.match(/filename="([^"]+)"/i);
    const filename = match ? match[1] : `ielts_eats_backup_${new Date().toISOString().slice(0, 10)}.zip`;
    const blob = await res.blob();
    return { blob, filename };
  },
  restoreBackupZip: (file: File, previewOnly = true) => {
    const fd = new FormData();
    fd.append("file", file);
    return request<BackupRestoreResponse>(
      `/api/backup/restore?preview_only=${previewOnly ? "true" : "false"}`,
      {
        method: "POST",
        body: fd,
      }
    );
  },
  setupVocabCourse: (payload: {
    target_ielts_band: number;
    duration_days: number;
    target_total_words: number;
    start_date?: string | null;
  }) =>
    request<VocabCourseOverview>("/api/vocab-course/setup", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  getVocabCourseOverview: () => request<VocabCourseOverview>("/api/vocab-course/overview"),
  getVocabCourseDay: (day: number) => request<VocabCourseDayDetail>(`/api/vocab-course/day/${day}`),
  markVocabCourseLearned: (day: number, vocab_ids: number[], learned = true) =>
    request<{
      plan_id: number;
      day_number: number;
      updated_count: number;
      learned: boolean;
      learned_at: string | null;
      day_learned_count: number;
      day_total_words: number;
    }>(`/api/vocab-course/day/${day}/learn`, {
      method: "POST",
      body: JSON.stringify({ vocab_ids, learned }),
    }),
  generateVocabCourseCloze: (day: number, set_count: number, include_pos_hints = false) =>
    request<VocabCourseClozeGenerated>(`/api/vocab-course/day/${day}/cloze/generate`, {
      method: "POST",
      body: JSON.stringify({ set_count, include_pos_hints }),
    }),
  submitVocabCourseCloze: (day: number, cloze_set_id: number, answers: Record<string, string>) =>
    submitOnce<VocabCourseClozeResult>(`/api/vocab-course/day/${day}/cloze/submit`, { cloze_set_id, answers }),
  getVocabCourseReviewQueue: (day: number) =>
    request<VocabCourseReviewQueue>(`/api/vocab-course/day/${day}/review-queue`),
  evaluateVocabCourseParagraph: (payload: {
    day_number: number;
    review_cycle: "day3" | "day7";
    target_vocab_ids: number[];
    user_paragraph: string;
  }) =>
    submitOnce<VocabCourseParagraphEvaluation>("/api/vocab-course/paragraph/evaluate", payload),
  getScalerStatus: (signal?: AbortSignal) =>
    request<ScalerStatusResponse>("/api/factory/scaler/status", signal ? { signal } : undefined),
  startScalerJob: (payload: {
    job_type: ScalerJobType;
    count: number;
    provider_override?: ScalerProviderOverride;
  }) =>
    request<ScalerStatusResponse>("/api/factory/scaler/start", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  stopScalerJob: () =>
    request<ScalerStatusResponse>("/api/factory/scaler/stop", {
      method: "POST",
    }),
};
