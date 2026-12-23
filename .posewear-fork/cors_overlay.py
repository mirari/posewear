"""Local preview overlay; keep upstream history and immutable asset URLs intact."""
import hashlib
import re
from pathlib import Path

def once(s, old, new):
    if s.count(old) != 1:
        raise ValueError('Unexpected upstream source near ' + old[:65])
    return s.replace(old, new)

def install(dist):
    dist = Path(dist)
    html = (dist/'index.html').read_bytes()
    sw = (dist/'sw.js').read_bytes()
    for name in ('palette', 'board-export'):
        (rel,) = re.findall(rb'src="/(assets/'+name.encode()+rb'\.[a-f0-9]{10}\.js)"', html)
        original = (dist/rel.decode()).read_bytes()
        s = original.decode().replace('\r\n','\n')
        if '// Local preview: CORS pixel access' in s:
            continue
        if name == 'palette':
            s = once(s, '    const paint = () => {', '''    // Local preview: CORS pixel access is independent of the display image.
    const src = img.dataset.src || img.currentSrc || img.src;
    if (!src || img.classList.contains('lo')) return;
    const readable = new Image();
    readable.crossOrigin = 'anonymous';
    readable.referrerPolicy = img.referrerPolicy || 'no-referrer';
    box.hidden = true;
    readable.onload = () => {''')
            s = once(s, 'const colors = extract(img);', 'const colors = extract(readable);')
            s = once(s, """    if (img.complete && img.naturalWidth && !img.classList.contains('lo')) paint();
    else img.addEventListener('load', paint, { once: true });""", '    readable.src = src;')
        else:
            s = once(s, "        img.crossOrigin = 'anonymous';\n", '')
            s = once(s, '      img.src = src;', """      // Local preview: CORS pixel access is needed even for paths that redirect.
      img.crossOrigin = 'anonymous';
      img.src = src;""")
            s = once(s, '        const img = await loadImage(ref, item);', """        const img = await loadImage(ref, item);
        if (!img && !item?.ext) throw new Error('Board image unavailable');""")
        blob = s.encode()
        new = ('assets/'+name+'.'+hashlib.sha256(blob).hexdigest()[:10]+'.js').encode()
        (dist/new.decode()).write_bytes(blob)
        assert rel in sw
        html, sw = html.replace(rel,new), sw.replace(rel,new)
    sw = re.sub(rb"const VERSION = 'posewear-[a-f0-9]+';",
                b"const VERSION = 'posewear-"+hashlib.sha256(html).hexdigest()[:10].encode()+b"';",sw,count=1)
    for filename,content in [('index.html',html),('sw.js',sw)]:
        dest = dist/filename
        tmp = dest.with_suffix('.cors-new')
        with tmp.open('xb') as f: f.write(content)
        tmp.replace(dest)

if __name__ == '__main__':
    import sys
    install(sys.argv[1])
