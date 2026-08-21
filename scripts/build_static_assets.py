from __future__ import annotations

import hashlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / 'app' / 'static'
ASSETS = {
    'theme-init.js': 'js',
    'styles.css': 'css',
    'graph.js': 'js',
    'app.js': 'js',
    'landing.js': 'js',
}


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:12]


def main() -> None:
    generated: dict[str, str] = {}
    for source_name, ext in ASSETS.items():
        source = STATIC / source_name
        stem = source_name[: -(len(ext) + 1)]
        for stale in STATIC.glob(f'{stem}.*.{ext}'):
            if re.fullmatch(rf'{re.escape(stem)}\.[0-9a-f]{{10,}}\.{ext}', stale.name):
                stale.unlink()
        target_name = f'{stem}.{digest(source)}.{ext}'
        (STATIC / target_name).write_bytes(source.read_bytes())
        generated[source_name] = target_name

    for html_name in ('app.html', 'landing.html'):
        path = STATIC / html_name
        text = path.read_text(encoding='utf-8')
        for source_name, target_name in generated.items():
            stem, ext = source_name.rsplit('.', 1)
            text = re.sub(
                rf'/static/{re.escape(stem)}(?:\.[0-9a-f]{{10,}})?\.{ext}',
                f'/static/{target_name}',
                text,
            )
        path.write_text(text, encoding='utf-8')

    print('Fingerprint map:')
    for source, target in generated.items():
        print(f'  {source} -> {target}')


if __name__ == '__main__':
    main()
