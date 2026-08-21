export type Route =
  | 'discover' | 'compare' | 'today' | 'path' | 'learn' | 'checkin'
  | 'progress' | 'mentor' | 'settings' | 'profile' | 'session';

export type EvidenceState = 'verified' | 'developing' | 'unverified' | 'not_started';
export type ResourceFormat = 'interactive' | 'project' | 'practice' | 'reading' | 'video';

export interface AuthState {
  authenticated: boolean;
  email: string | null;
  name: string | null;
  csrf_token?: string;
  user_id?: string;
}

export interface LearnerProfile {
  name: string;
  weekly_hours: number;
  deadline_weeks: number;
  preferred_formats: ResourceFormat[];
  context?: {
    experience_level?: 'beginner' | 'intermediate' | 'advanced' | 'mixed';
    preferred_session_minutes?: 25 | 45 | 60 | 90;
    pace_preference?: 'steady' | 'accelerated' | 'deep';
    interests?: string[];
    learning_objectives?: string[];
    completed_courses?: string[];
  };
}

export interface GoalInfo {
  title: string;
  summary?: string;
}

export interface RecommendationScore {
  coverage: number;
  level_fit: number;
  preference_fit: number;
  quality: number;
  semantic_similarity: number;
  credibility: number;
  time_fit: number;
  session_fit: number;
  feedback: number;
}

export interface LearningResource {
  id: string;
  title: string;
  provider?: string;
  url?: string;
  skill: string;
  format?: ResourceFormat | string;
  duration_hours?: number;
  credibility?: number;
  score_breakdown?: Partial<RecommendationScore>;
}

export interface GraphNode {
  id: string;
  label: string;
  description: string;
  state: EvidenceState;
  unlock_count: number;
}

export interface GraphEdge {
  from: string;
  to: string;
  drives_path: boolean;
  origin?: 'authored' | 'human_promoted' | 'ai_verified' | 'ai_proposed' | 'evidence';
  confidence?: number;
}

export interface GraphPayload {
  nodes: GraphNode[];
  edges: GraphEdge[];
  edge_summary?: Record<string, number>;
}

export interface AssessmentQuestion {
  id: string;
  skill: string;
  prompt: string;
  options: string[];
  difficulty: number;
}

export interface AssessmentState {
  ready: boolean;
  generated?: number;
  stage?: string;
  question?: AssessmentQuestion;
}

export function isAuthState(value: unknown): value is AuthState {
  if (!value || typeof value !== 'object') return false;
  const candidate = value as Record<string, unknown>;
  return typeof candidate.authenticated === 'boolean';
}
