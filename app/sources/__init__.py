"""投稿來源。目前支援 Google 表單回覆的「發布到網路 CSV」。"""

from .google_sheet import Submission, fetch_submissions

__all__ = ["Submission", "fetch_submissions"]
