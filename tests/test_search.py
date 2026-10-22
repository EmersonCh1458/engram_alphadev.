"""S1 lexical lookup tests: trigram matching, CJK fallback, LIKE escaping."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engram import model  # noqa: E402
from engram.config import resolve_paths  # noqa: E402
from engram.store import Store, normalize_query  # noqa: E402


class SearchTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.store = Store(resolve_paths(self._tmp.name))
        self.addCleanup(self.store.close)
        self.claim = self.add_claim(
            "DSH 插件配置修改后必须重启",
            "改 cordis.yml 之后要重启宿主",
        )
        self.lesson = self.add_claim("睡眠期只产提案", "睡眠整理不得直接改真值")
        self.english = self.add_claim("FTS trigram", "trigram tokenizer handles CJK")

    def add_claim(self, subject: str, obj: str) -> str:
        return self.store.add_node(
            "claim",
            {"subject": subject, "predicate": "说明", "object": obj},
            host="dsh",
        )

    def test_three_char_cjk_query_hits(self) -> None:
        hits = self.store.find("插件配置")
        self.assertEqual([hit["id"] for hit in hits], [self.claim])

    def test_two_char_query_falls_back_to_like(self) -> None:
        # trigram MATCH silently returns nothing for 2-char queries.
        hits = self.store.find("配置")
        self.assertEqual([hit["id"] for hit in hits], [self.claim])
        self.assertEqual(len(self.store.find("睡眠")), 1)

    def test_english_query_hits(self) -> None:
        self.assertEqual([hit["id"] for hit in self.store.find("trigram")], [self.english])

    def test_percent_is_not_a_wildcard(self) -> None:
        percent = self.add_claim("完成度 100%", "literal percent inside text")
        # two-char query forces the LIKE branch, where % must be escaped
        self.assertEqual([hit["id"] for hit in self.store.find("0%")], [percent])
        self.assertEqual([hit["id"] for hit in self.store.find("%")], [percent])

    def test_multi_term_query_is_conjunctive(self) -> None:
        combined = self.add_claim("插件配置与重启宿主", "改完插件配置要重启宿主")
        hits = self.store.find("插件配置 重启宿主")
        self.assertIn(combined, [hit["id"] for hit in hits])
        self.assertEqual(self.store.find("插件配置 不存在的词"), [])

    def test_multi_term_with_short_term_uses_like(self) -> None:
        combined = self.add_claim("插件配置与重启宿主", "改完插件配置要重启宿主")
        hits = self.store.find("重启 配")
        self.assertIn(combined, [hit["id"] for hit in hits])

    def test_underscore_is_not_a_wildcard(self) -> None:
        hits = self.store.find("_")
        self.assertEqual(hits, [])

    def test_empty_query_rejected(self) -> None:
        with self.assertRaises(model.EngramError):
            self.store.find("   ")

    def test_result_shape(self) -> None:
        hit = self.store.find("睡眠期")[0]
        self.assertEqual(
            set(hit),
            {
                "id", "type", "status", "title",
                "host", "project", "scope", "created_at", "updated_at",
            },
        )
        self.assertEqual(hit["type"], "claim")

    def test_limit_is_respected(self) -> None:
        for index in range(5):
            self.add_claim(f"重复主题 {index}", "同一段文字重复出现")
        self.assertEqual(len(self.store.find("重复主题", limit=2)), 2)


class QueryNormalizationTest(unittest.TestCase):
    """Quoted / mixed / punctuation / dash queries share one normalizer.

    The old splitter treated `"rollback cache"` as one quoted FTS token and
    raised `fts5: syntax error` on `-rollback`; both were user-visible bugs.
    """

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.store = Store(resolve_paths(self._tmp.name))
        self.addCleanup(self.store.close)
        self.rollback = self.add_claim(
            "rollback cache", "rollback cache 降低缓存回滚风险"
        )
        self.other = self.add_claim("alpha beta", "unrelated english text here")

    def add_claim(self, subject: str, obj: str) -> str:
        return self.store.add_node(
            "claim",
            {"subject": subject, "predicate": "说明", "object": obj},
            host="dsh",
        )

    def ids(self, query: str) -> list[str]:
        return [hit["id"] for hit in self.store.find(query)]

    def test_quoted_phrase_is_not_one_fts_token(self) -> None:
        self.assertEqual(self.ids('"rollback cache"'), self.ids("rollback cache"))
        self.assertEqual(self.ids('"rollback cache"'), [self.rollback])

    def test_quoted_mixed_with_bare_words(self) -> None:
        self.assertEqual(self.ids('"rollback cache" 缓存'), [self.rollback])
        self.assertEqual(self.ids('rollback "cache 缓存"'), [self.rollback])

    def test_single_quotes_and_smart_quotes_are_stripped(self) -> None:
        self.assertEqual(self.ids("'rollback cache'"), [self.rollback])
        self.assertEqual(self.ids("“rollback cache”"), [self.rollback])

    def test_pure_punctuation_reports_nothing_to_search(self) -> None:
        for query in ("!!! ???", '""', "---", "；；。"):
            with self.assertRaises(model.EngramError) as caught:
                self.store.find(query)
            self.assertIn("没有可检索", str(caught.exception))

    def test_dash_prefixed_queries_are_safe(self) -> None:
        # FTS5 reads a leading '-' as NOT; stripping it keeps the query a plain
        # search instead of raising a syntax error.
        self.assertEqual(self.ids("-rollback"), [self.rollback])
        self.assertEqual(self.ids("-rollback -cache"), [self.rollback])
        self.assertEqual(self.ids("-rollback alpha"), [])

    def test_terms_are_deduped_and_lowercased(self) -> None:
        self.assertEqual(self.ids("ROLLBACK rollback Rollback"), [self.rollback])
        self.assertEqual(self.ids("rollback rollback cache cache"), [self.rollback])

    def test_normalize_helper_contract(self) -> None:
        self.assertEqual(normalize_query('"Rollback Cache"'), ["rollback", "cache"])
        self.assertEqual(normalize_query("  -rollback   +基金 ,"), ["rollback", "基金"])
        self.assertEqual(normalize_query("!!! ???"), [])
        self.assertEqual(normalize_query(""), [])


if __name__ == "__main__":
    unittest.main()
