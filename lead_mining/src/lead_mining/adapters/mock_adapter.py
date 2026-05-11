from __future__ import annotations

from datetime import datetime, timedelta
from typing import List, Tuple

from lead_mining.adapters.base import BaseAdapter
from lead_mining.core.types import CrawlIssue, RawComment


class MockAdapter(BaseAdapter):
    def collect(self) -> Tuple[List[RawComment], List[CrawlIssue]]:
        now = datetime.now()
        rows = [
            RawComment(
                source="mock_keyword:半包报价",
                platform="xiaohongshu",
                crawl_time=now,
                content_link="https://www.xiaohongshu.com/explore/mock-001",
                nickname="沈阳业主小王",
                comment_text="求推荐沈阳靠谱装修公司，120平，半包预算20万左右，6月交房。",
                comment_time=(now - timedelta(hours=2)).isoformat(timespec="seconds"),
                competitor="竞品A",
            ),
            RawComment(
                source="mock_keyword:求推荐装修公司",
                platform="douyin",
                crawl_time=now,
                content_link="https://www.douyin.com/video/mock-002",
                nickname="朝阳区新房装修",
                comment_text="北京朝阳新房90平，想做现代简约，有没有全包推荐？预算15万。",
                comment_time=(now - timedelta(hours=3)).isoformat(timespec="seconds"),
                competitor="竞品B",
            ),
            RawComment(
                source="mock_keyword:沈阳交房",
                platform="xiaohongshu",
                crawl_time=now,
                content_link="https://www.xiaohongshu.com/explore/mock-003",
                nickname="小朱在沈阳",
                comment_text="沈阳浑南刚交房，100平，第一次装修，担心增项，预算18万。",
                comment_time=(now - timedelta(hours=5)).isoformat(timespec="seconds"),
                competitor="",
            ),
            RawComment(
                source="mock_keyword:120平装修",
                platform="douyin",
                crawl_time=now,
                content_link="https://www.douyin.com/video/mock-004",
                nickname="沪漂买房记",
                comment_text="上海120平三居想改四居，预算30万，求设计和施工一体公司。",
                comment_time=(now - timedelta(hours=7)).isoformat(timespec="seconds"),
                competitor="竞品C",
            ),
            RawComment(
                source="mock_keyword:装修避坑",
                platform="xiaohongshu",
                crawl_time=now,
                content_link="https://www.xiaohongshu.com/explore/mock-005",
                nickname="南京业主Ada",
                comment_text="预算12万，套内78平，想要北欧风，哪家口碑好不拖工期？",
                comment_time=(now - timedelta(hours=9)).isoformat(timespec="seconds"),
                competitor="",
            ),
            RawComment(
                source="mock_account:竞品账号",
                platform="douyin",
                crawl_time=now,
                content_link="https://www.douyin.com/video/mock-006",
                nickname="广州刚需家庭",
                comment_text="广州85平老房翻新，水电重做大概多少钱？",
                comment_time=(now - timedelta(hours=11)).isoformat(timespec="seconds"),
                competitor="竞品B",
            ),
        ]
        return rows, []

