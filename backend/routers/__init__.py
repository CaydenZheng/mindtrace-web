from routers.auth import router as auth_router
from routers.records import router as records_router
from routers.think_guidance import router as think_guidance_router
from routers.echo import router as echo_router
from routers.profile import router as profile_router
from routers.ai import router as ai_router
from routers.memory import router as memory_router
from routers.guidance_feedback import router as guidance_feedback_router

__all__ = [
    "auth_router",
    "records_router",
    "think_guidance_router",
    "echo_router",
    "profile_router",
    "ai_router",
    "memory_router",
    "guidance_feedback_router",
]
