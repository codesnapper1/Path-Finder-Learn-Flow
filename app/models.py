from pydantic import BaseModel, Field
from typing import Any, List, Dict, Optional

class SessionBootstrapIn(BaseModel):
    legacy_user_id: Optional[str] = Field(default=None, max_length=80)


class AuthSignupIn(BaseModel):
    email: str = Field(min_length=5, max_length=254)
    password: str = Field(min_length=8, max_length=128)
    name: str = Field(default="Learner", min_length=1, max_length=80)

class AuthLoginIn(BaseModel):
    email: str = Field(min_length=5, max_length=254)
    password: str = Field(min_length=8, max_length=128)

class ProfileIn(BaseModel):
    user_id: str
    name: str = "Learner"
    goal: str
    weekly_hours: float = Field(gt=0, le=80)
    deadline_weeks: int = Field(gt=0, le=156)
    preferred_formats: List[str] = Field(default_factory=lambda:["interactive", "project"], max_length=8)
    claimed_skills: Dict[str, float] = Field(default_factory=dict)

class ProfileUpdate(BaseModel):
    name: Optional[str] = None
    goal: Optional[str] = None
    weekly_hours: Optional[float] = Field(default=None, gt=0, le=80)
    deadline_weeks: Optional[int] = Field(default=None, gt=0, le=156)
    preferred_formats: Optional[List[str]] = None
    interests: Optional[List[str]] = None
    experience_level: Optional[str] = None
    completed_courses: Optional[List[str]] = None
    learning_objectives: Optional[List[str]] = None
    preferred_session_minutes: Optional[int] = Field(default=None, ge=15, le=180)
    pace_preference: Optional[str] = None

class SessionStart(BaseModel):
    user_id: str
    skill: Optional[str] = None

class AnswerIn(BaseModel):
    selected: int

class ResourceProgressIn(BaseModel):
    user_id: str
    progress: float = Field(ge=0, le=1)

class FeedbackIn(BaseModel):
    user_id: str
    difficulty: Optional[str] = None
    useful: Optional[bool] = None

class MentorIn(BaseModel):
    user_id: str = Field(min_length=4, max_length=80)
    message: str = Field(min_length=1, max_length=2000)

class GoalParseIn(BaseModel):
    message: str = Field(min_length=1, max_length=2000)

class GoalAnalyzeIn(BaseModel):
    message: str = Field(min_length=8, max_length=2000)

class GoalCommitIn(BaseModel):
    user_id: str
    name: str = "Learner"
    goal_text: str
    analysis: Dict
    weekly_hours: float = Field(gt=0, le=80)
    deadline_weeks: int = Field(gt=0, le=156)
    preferred_formats: List[str] = Field(default_factory=lambda:["interactive", "project"], max_length=8)
    interests: List[str] = Field(default_factory=list, max_length=20)

class AIQuestionGenerateIn(BaseModel):
    user_id: str
    skill: str
    count: int = Field(default=5, ge=3, le=8)


class LearningSessionStartIn(BaseModel):
    user_id: str
    resource_id: str

class LearningSessionUpdateIn(BaseModel):
    notes: Optional[str] = None
    reflection: Optional[str] = None
    phase: Optional[str] = None
    elapsed_seconds: Optional[int] = Field(default=None, ge=0, le=86400)
    completed_steps: Optional[List[str]] = None

class LearningSessionCompleteIn(BaseModel):
    confidence_after: Optional[int] = Field(default=None, ge=1, le=5)
    reflection: Optional[str] = None

class LearningCoachIn(BaseModel):
    message: str = Field(min_length=1, max_length=1600)
    step_id: Optional[str] = Field(default=None, min_length=1, max_length=80)

class LearningContentPrepareIn(BaseModel):
    user_id: str
    resource_id: str
    force: bool = False

class LearningValidateIn(BaseModel):
    response: str = Field(min_length=3, max_length=6000)
    step_id: str = Field(min_length=1, max_length=80)


class CareerDiscoverIn(BaseModel):
    user_id: Optional[str] = None
    statement: str = ''
    claimed_skills: Dict[str, float] = Field(default_factory=dict)
    interests: List[str] = Field(default_factory=list)
    work_preferences: List[str] = Field(default_factory=list)
    goals: List[str] = Field(default_factory=list)
    answers: Dict[str, str] = Field(default_factory=dict)
    weekly_hours: Optional[float] = Field(default=None, gt=0, le=80)
    deadline_weeks: Optional[int] = Field(default=None, gt=0, le=156)
    experience_level: str = 'mixed'
    completed_courses: List[str] = Field(default_factory=list)
    learning_objectives: List[str] = Field(default_factory=list)
    preferred_formats: List[str] = Field(default_factory=lambda:['interactive','project'])
    preferred_session_minutes: int = Field(default=45, ge=15, le=180)
    pace_preference: str = 'steady'
    use_ai: bool = True

class CareerCompareIn(CareerDiscoverIn):
    career_ids: List[str] = Field(default_factory=list)
    careers: List[Dict] = Field(default_factory=list)

class ReadinessPredictIn(BaseModel):
    features: Dict[str, Any]


class WhatIfEventIn(BaseModel):
    skill: str = Field(min_length=1, max_length=100)
    score: float = Field(default=1.0, ge=0.0, le=1.0)
    weight: float = Field(default=1.5, ge=0.1, le=3.0)
    repeat: int = Field(default=1, ge=1, le=10)


class WhatIfRequestIn(BaseModel):
    events: List[WhatIfEventIn] = Field(default_factory=list, max_length=20)
    days_elapsed: float = Field(default=0.0, ge=0.0, le=3650.0)


class CareerSelectIn(BaseModel):
    user_id: str
    name: str = 'Learner'
    career_id: str = ''
    career: Dict = Field(default_factory=dict)
    statement: str = ''
    profile: Dict = Field(default_factory=dict)
    answers: Dict[str, str] = Field(default_factory=dict)
    weekly_hours: float = Field(default=6, gt=0, le=80)
    deadline_weeks: int = Field(default=24, gt=0, le=156)
    preferred_formats: List[str] = Field(default_factory=lambda:['interactive','project'])
    experience_level: str = 'mixed'
    completed_courses: List[str] = Field(default_factory=list)
    learning_objectives: List[str] = Field(default_factory=list)
    preferred_session_minutes: int = Field(default=45, ge=15, le=180)
    pace_preference: str = 'steady'
    shortlist: List[Dict] = Field(default_factory=list)
