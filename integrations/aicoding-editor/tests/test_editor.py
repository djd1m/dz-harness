import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'plugins/aicoding-editor/skills/prepare-note/scripts'))
import hermes as h


class Editor(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root/'out'
        self.blog = self.root/'blog.json'
        self.archive = self.root/'handoff.zip'
        self.blog.write_bytes(h.encode({'entries':[{
            'slug':'demo','kind':'note','title':'Заметка',
            'body':{'sections':[{'id':'one','h':'Опыт'}]}}]}))
        self.files = {'CODEX-INTEGRATION.md': b'text'}
        self.manifest = dict(article=h.article_url('demo'),count=2,assets=[])
        for i,title in enumerate(['Заметка','Опыт']):
            name = f'assets/0{i}-test.webp'
            buf = io.BytesIO()
            Image.new('RGB',(1400,700)).save(buf,format='WEBP')
            data = self.files[name] = buf.getvalue()
            self.manifest['assets'].append(dict(file=name,bytes=len(data),sha256=h.digest(data),
                dimensions=[1400,700],alt=f'Шутка {i}',caption='Редакционная шутка',
                heading=title,heading_level=i+1))

    def run_verify(self, tamper=False, previous=None):
        self.files['manifest.json'] = h.encode(self.manifest)
        sums = ''.join(f'{h.digest(data)}  {name}\n' for name,data in self.files.items())
        with zipfile.ZipFile(self.archive,'w') as z:
            z.writestr('SHA256SUMS',sums)
            for name,data in self.files.items():
                z.writestr(name,data + (b'x' if tamper else b''))
        h.verify(self.blog,'demo',self.archive,self.out,previous)

    def rejected(self):
        with self.assertRaises(ValueError):
            self.run_verify()
        self.assertFalse(self.out.exists())

    def test_brief(self):
        post = self.root/'post.md'
        post.write_text('---\nkind: note\nslug: demo\ntitle: Заметка\n---\n## Опыт\n~~~\n## Код\n~~~\n## Выводы\n')
        h.brief(post,self.out)
        get = lambda folder: json.loads((folder/'request.json').read_text())
        r = get(self.out)
        self.assertEqual([x['heading'] for x in r['slots']],['Заметка','Опыт','Выводы'])
        self.assertEqual(r['status'],'draft')
        h.brief(post,self.root/'again')
        self.assertEqual(r,get(self.root/'again'))
        with self.assertRaises(FileExistsError):
            h.brief(post,self.out)

    def test_map_by_heading(self):
        self.manifest['assets'].reverse()
        self.run_verify()
        result = json.loads((self.out/'blog-memes.patch.json').read_bytes())['demo']
        self.assertEqual(result['one']['alt'],'Шутка 1')
        self.assertEqual(result['cover']['src'],'/blog/demo/assets/00-test.webp')
        self.assertEqual((self.out/'assets/00-test.webp').read_bytes(),self.files['assets/00-test.webp'])

    def test_changed_title(self):
        self.manifest['assets'][0]['heading']='Старый'
        self.rejected()
        self.run_verify(previous='Старый')

    def test_wrong_section(self):
        self.manifest['assets'][1]['heading']='Лишнее'
        self.rejected()

    def test_wrong_article(self):
        self.manifest['article']=h.article_url('other')
        self.rejected()

    def test_bad_alt(self):
        self.manifest['assets'][0]['alt']=' '
        self.rejected()

    def test_tamper(self):
        with self.assertRaisesRegex(ValueError,'SHA256SUMS'):
            self.run_verify(tamper=True)
        self.assertFalse(self.out.exists())

    def test_path(self):
        self.files['../escape']=b'x'
        self.rejected()
        self.assertFalse((self.root/'escape').exists())

    def test_bad_dimensions(self):
        self.manifest['assets'][0]['dimensions']=[700,350]
        self.rejected()

    def test_reuse(self):
        self.run_verify()
        with self.assertRaises(FileExistsError):
            self.run_verify()
