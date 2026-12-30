"""检查 Compose 中的启动程序、内嵌源码和文件边界，不运行容器。"""
import sys
import os
import textwrap
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipfile
import base64
import io

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'tools'),str(ROOT/'app')]
from package import compose,FILES,preview
from server import inside_network


class Distribution(unittest.TestCase):
    def test_embedded_sources(self):
        # 只读取 base64 内容，避免执行磁盘上的配置文件。
        manifest=(ROOT/'compose.yaml').read_text(encoding='utf8')
        start=textwrap.dedent(manifest.split('      - |\n',1)[1])
        self.assertLess(len(start.encode('utf-8')),120000)
        self.assertNotIn('$',start)
        data=base64.b64decode(start.split('"""')[1])
        import hashlib
        self.assertIn(hashlib.sha256(data).hexdigest(),start)
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            self.assertEqual(set(z.namelist()),set(FILES))
            for key in FILES:
                self.assertEqual(z.read(key),(ROOT/'app'/key).read_bytes())

    def test_bootstrap_in_temp_folder(self):
        launch=textwrap.dedent(compose().split('      - |\n',1)[1])
        before=os.umask(0o077)
        try:
            with TemporaryDirectory() as tmp,patch('tempfile.tempdir', tmp),patch('os.execv') as start:
                exec(launch,{})
                start.assert_called_once()
                root=Path(start.call_args[0][1][-1]).parent
                for key in FILES:
                    self.assertEqual((root/key).read_bytes(),(ROOT/'app'/key).read_bytes())
        finally:
            os.umask(before)

    def test_offline_html(self):
        html=preview()
        self.assertIn('window.DeskPreview=',html)
        self.assertNotIn('src="/',html)
        self.assertNotIn('href="/',html)
        self.assertNotIn('src="https:',html)
        self.assertNotIn('undefined%</',html)

    def test_local_access(self):
        for ip in ['127.0.0.1','192.168.1.10','100.100.1.4','172.17.0.5','::1','::ffff:192.168.1.1']:
            self.assertTrue(inside_network(ip))
        for ip in ['192.0.2.10','2001:db8::1']:
            self.assertFalse(inside_network(ip))
