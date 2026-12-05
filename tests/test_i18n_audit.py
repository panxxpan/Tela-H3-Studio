import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools import audit_i18n as audit


class LocalizationAuditTests(unittest.TestCase):
    def test_frontend_finds_display_text_without_treating_inputs_as_messages(self):
        markup = """
        <!-- 注释文字 -->
        <button data-i18n-key="action.export" title="导出帮助">导出作品</button>
        <input value="内部输入" placeholder="输入作品名">
        <select><option value="内部标识">自动选择</option></select>
        <textarea placeholder="请输入提示词">样例生成提示词</textarea>
        <span data-i18n-skip title="用户文件名">用户文本</span>
        <script>
          const internal = '技术标识';
          const args = ['--prompt=画一只猫'];
          syncVidField('prompt', I18n.text('第一段画面描述'));
          toast('下载失败：角色图.png');
          btn.textContent = ready ? '任务完成' : '等待任务';
          /* i18n: include */ const labels = ['刷新目录'];
        </script>
        """
        found = audit.scan({"studio/static/index.html": markup})
        self.assertEqual({item.text for item in found}, {
            "导出帮助", "导出作品", "输入作品名", "自动选择", "请输入提示词",
            "下载失败：角色图.png", "任务完成", "等待任务", "刷新目录",
        })
        self.assertEqual(next(item.key for item in found if item.text == "导出作品"), "action.export")
        # A known message prefix should not flag the Chinese filename.
        self.assertEqual(audit.missing_parts("下载失败：角色图.png", {"下载失败": "Download failed"}, None), set())

    def test_backend_scans_presentation_sinks_and_excludes_inference_data(self):
        source = """
prompt = '生成内容只用于推理'
args = ['--prompt', '画一只猫']
checkpoint = '模型.safetensors'
raise ValueError('内部技术错误')
raise HTTPException(status_code=400, detail='请先选择模型')
TASKS.start_task('render', '正在生成视频', render, prompt)
TASKS.log(f'已输出 {name}，请查看结果。')
TASKS.log(f'[PROMPT UTF-8] {prompt or "默认提示词"}')
return_value = {'summary': '安全检查通过', 'prompt': '用户提示', 'model_id': '内部模型'}
label_text = '标记的界面文案'  # i18n: include
"""
        found = audit.scan({"studio/feature.py": source})
        self.assertEqual({item.text for item in found}, {
            "请先选择模型", "正在生成视频", "已输出", "，请查看结果。",
            "安全检查通过", "标记的界面文案",
        })

    def test_reports_changes_and_new_complete_messages_against_baseline(self):
        path = "studio/static/index.html"
        old = '<button data-i18n-key="action.save">保存</button>\n<p>下载所选模型</p>'
        new = '<button data-i18n-key="action.save">保存作品</button>\n<p>下载所选模型包</p>'
        with TemporaryDirectory() as directory:
            root = Path(directory)
            self.write_locales(root, {"action.save": "保存"}, {"action.save": "Save"})
            with patch.object(audit, "read_sources", side_effect=[{path: new}, {path: old}]):
                report = audit.audit(root, "pre-update")
        self.assertEqual({item["match"] for item in report["changed"]}, {"stable key", "similar wording"})
        self.assertEqual({item["text"] for item in report["new_source"]}, {"保存作品", "下载所选模型包"})
        self.assertIn("Chinese label differs from dictionary", {item["issue"] for item in report["inconsistencies"]})

    def test_finds_missing_unused_and_inconsistent_entries_without_writing(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            locales = self.write_locales(root, {"已安装": "已安装", "已移除": "已移除"},
                                         {"已安装": "Ready to use", "已移除": "Removed"})
            (locales / "fr.json").write_text('{"已安装":"Installé","已安装":"Prêt","bad.key":42}',
                                             encoding="utf-8")
            (root / "studio/static/index.html").write_text("<p>已安装 · 下载失败</p>", encoding="utf-8")
            before = {p.name: p.read_bytes() for p in locales.iterdir()}
            result = audit.audit(root, runtime_missing=["下载失败", "用户创作内容"])
            self.assertEqual(before, {p.name: p.read_bytes() for p in locales.iterdir()})
        self.assertEqual({(item["locale"], item["key"], item["seen_at_runtime"]) for item in result["missing"]},
                         {("en", "下载失败", True), ("fr", "下载失败", False)})
        self.assertIn("已移除", result["possibly_unused"]["en"])
        self.assertEqual(result["runtime_unmatched_count"], 1)
        self.assertEqual({item["issue"] for item in result["inconsistencies"]}, {
            "duplicate key", "expected a nonempty key and string", "missing Chinese dictionary key",
        })

    @staticmethod
    def write_locales(root, zh, en):
        locales = root / "studio/static/locales"
        locales.mkdir(parents=True)
        for name, mapping in (("zh-CN", zh), ("en", en)):
            (locales / f"{name}.json").write_text(json.dumps(mapping, ensure_ascii=False), encoding="utf-8")
        return locales
