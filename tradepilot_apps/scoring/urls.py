from django.urls import URLPattern, URLResolver, path

from tradepilot_apps.scoring.controllers.config import ConfigViewController
from tradepilot_apps.scoring.controllers.queue import QueueViewController
from tradepilot_apps.scoring.controllers.score import ScoreViewController

urlpatterns: list[URLPattern | URLResolver] = [
    path("config/get/", ConfigViewController.get, name="scoring-config-get"),
    path("config/get_all/", ConfigViewController.get_all, name="scoring-config-get-all"),
    path("config/activate/", ConfigViewController.activate, name="scoring-config-activate"),
    path("score/create/", ScoreViewController.create, name="scoring-score-create"),
    path("score/create_manual/", ScoreViewController.create_manual, name="scoring-score-create-manual"),
    path("score/get/", ScoreViewController.get, name="scoring-score-get"),
    path("score/get_all/", ScoreViewController.get_all, name="scoring-score-get-all"),
    path("queue/get_all/", QueueViewController.get_all, name="scoring-queue-get-all"),
    path("queue/summary/get/", QueueViewController.summary, name="scoring-queue-summary-get"),
]
