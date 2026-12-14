"""Локальное задание и проверка комплекта. Без отправки и записи в сайт."""
import argparse
import hashlib
import io
import json
import re
import stat
import zipfile
from pathlib import Path
import yaml
from PIL import Image


def check(ok, message):
    if not ok:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encode(obj):
    return (json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True) + '\n').encode()


def article_url(slug):
    check(isinstance(slug, str) and re.fullmatch('[a-z0-9]+(?:-[a-z0-9]+)*', slug), 'Неверный slug')
    return f'https://aicoding.space/blog/{slug}/'


def clean(text):
    check(isinstance(text, str) and text.strip() and len(text.splitlines()) == 1, 'Нужна непустая строка')
    return text


def headings(body):
    fence = None
    for line in body.splitlines():
        if fence:
            if re.fullmatch(r' {0,3}' + fence[0] + '{' + str(len(fence)) + r',}\s*', line):
                fence = None
        elif match := re.match(r'^ {0,3}(`{3,}|~{3,})', line):
            fence = match[1]
        elif match := re.match(r'^ {0,3}##[ \t]+(.+)', line):
            yield clean(re.sub(r'\s+#+\s*$', '', match[1]).strip())
    check(not fence, 'Незакрытый блок кода')


def brief(post, out):
    raw = post.read_text(encoding='utf-8-sig')
    check(raw.startswith('---\n'), 'Нет заголовка YAML')
    header, body = re.split(r'^---[ \t]*$', raw[4:], maxsplit=1, flags=re.M)
    meta = yaml.safe_load(header)
    check(meta['kind'] == 'note', 'Ожидалась заметка')
    titles = [clean(meta['title']), *headings(body)]
    check(len(set(titles[1:])) == len(titles)-1, 'Различите повторяющиеся H2')
    slots = [dict(heading=t, heading_level=2 if i else 1) for i,t in enumerate(titles)]
    request = dict(version=1, article=article_url(meta['slug']), slots=slots,
                   dimensions=[1400,700], caption='Редакционная шутка', format='webp')
    request['request_id'] = digest(encode(request))
    request['status'] = 'draft'
    lines = ['Гермес, подготовь мемы для заметки ' + request['article'], '',
             'Придумай оригинальные визуальные шутки на русском языке. Не приписывай героям реальные цитаты.']
    for i, t in enumerate(titles):
        lines.append(f'{i+1}. ' + ('После H2' if i else 'Обложка после H1') + f' «{t}»')
    lines += ['', 'WebP 1400 × 700, формат 2:1. Проверь читаемость при ширине 328 px.',
              'Сначала покажи варианты на согласование. Подготовь к каждому точный русский alt с надписью.',
              'После одобрения собери asset-handoff.zip с assets/*.webp, manifest.json, CODEX-INTEGRATION.md и SHA256SUMS.',
              'В manifest.json укажи article, count и массив assets. Для каждого файла нужны file, heading, heading_level, alt, caption («Редакционная шутка»), dimensions ([1400, 700]), bytes, sha256.',
              'В SHA256SUMS включи каждый файл кроме самого списка. Не публикуй материалы.']
    out.mkdir(parents=True, exist_ok=False)
    (out/'request.json').write_bytes(encode(request))
    (out/'hermes.md').write_text('\n'.join(lines)+'\n', encoding='utf-8')
    print(f'Нужны мемы от Гермеса — {len(slots)} шт. Задание подготовлено, отправки не было.')


def unpack(path):
    check(path.stat().st_size <= 32*1024**2, 'Слишком большой ZIP')
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        check(len(names) <= 100 and len(names)==len(set(names)), 'Повтор или слишком много файлов')
        check(sum(m.file_size for m in z.infolist()) <= 32*1024**2, 'Превышен лимит распаковки')
        files = {}
        for m in z.infolist():
            name = m.filename
            check(not stat.S_ISLNK(m.external_attr >> 16), 'Символическая ссылка')
            if name == 'assets/':
                continue
            check(name in ('manifest.json','CODEX-INTEGRATION.md','SHA256SUMS')
                  or re.fullmatch(r'assets/[a-zA-Z0-9][a-zA-Z0-9_-]*\.webp',name), 'Посторонний файл или путь')
            files[name] = z.read(m)
    sums = {}
    for line in files.pop('SHA256SUMS').decode().splitlines():
        match = re.fullmatch(r'([a-fA-F0-9]{64}) [ *](.+)',line)
        check(match and match[2] not in sums, 'Некорректный SHA256SUMS')
        sums[match[2]] = match[1].lower()
    check(sums == {n:digest(b) for n,b in files.items()}, 'SHA256SUMS не совпадает с файлами')
    check('CODEX-INTEGRATION.md' in files, 'Нет инструкции по интеграции')
    return files


def verify(blog, slug, archive, out, previous_title=None):
    files = unpack(archive)
    m = json.loads(files.pop('manifest.json'))
    files.pop('CODEX-INTEGRATION.md')
    check(m['article']==article_url(slug), 'Комплект для другой статьи')
    entry, = [e for e in json.loads(blog.read_bytes())['entries'] if e.get('slug')==slug]
    check(entry['kind']=='note','Ожидалась заметка')
    slots = {(1,entry['title']):'cover'}
    for s in entry['body']['sections']:
        key = (2,s['h'])
        check(key not in slots and clean(s['id']) not in slots.values(), 'Повтор H2 или ID')
        slots[key] = s['id']
    assets = m['assets']
    check(len(slots)==m['count']==len(assets)==len(files), 'Количество мемов не совпало')
    check(len({a['file'] for a in assets})==len(files), 'Повтор файла')
    patch = {}
    for a in assets:
        name = a['file']
        key = (a['heading_level'],a['heading'])
        if previous_title and key==(1,previous_title):
            key = (1,entry['title'])
            print('Обложка привязана по явно указанному прежнему H1.')
        check(key in slots, 'Заголовок изменён или повторён. Проверьте соответствие мема.')
        data = files[name]
        check(a['bytes']==len(data) and a['sha256']==digest(data), 'Неверные размер или хеш в манифесте')
        with Image.open(io.BytesIO(data),formats=['WEBP']) as img:
            check(list(img.size)==a['dimensions']==[1400,700] and not img.is_animated, 'Неверный формат изображения')
            img.load()
        check(a['caption']=='Редакционная шутка', 'Уточните подпись')
        patch[slots.pop(key)] = dict(src=f'/blog/{slug}/{name}',alt=clean(a['alt']))
    out.mkdir(parents=True,exist_ok=False)
    (out/'assets').mkdir()
    for name,data in files.items():
        (out/name).write_bytes(data)
    (out/'blog-memes.patch.json').write_bytes(encode({slug:patch}))
    print(f'Проверено мемов — {len(patch)}. Нужна редакционная вычитка. Сайт не изменён.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest='command',required=True)
    b = subs.add_parser('brief',help='Подготовить черновик задания')
    b.add_argument('post',type=Path)
    b.add_argument('out',type=Path)
    v = subs.add_parser('verify',help='Проверить ZIP и подготовить файлы')
    v.add_argument('blog',type=Path)
    v.add_argument('slug')
    v.add_argument('archive',type=Path)
    v.add_argument('out',type=Path)
    v.add_argument('--previous-title')
    args = vars(parser.parse_args())
    try:
        {'brief':brief,'verify':verify}[args.pop('command')](**args)
    except (ValueError,TypeError,AttributeError,OSError,KeyError,zipfile.BadZipFile,yaml.YAMLError,RuntimeError) as err:
        parser.error(str(err))
