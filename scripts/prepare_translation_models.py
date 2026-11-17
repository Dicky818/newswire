#!/usr/bin/env python3
"""Build-time install of SHA256-pinned Argos models, with no DB or credentials."""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import zipfile
import httpx

MANIFEST = Path(__file__).with_name('translation_models.json')


def install(spec: dict, output: Path):
    pair = spec['pair']
    approved_download = spec['url'].startswith(('https://argos-net.com/v1/', 'https://files.manuscdn.com/user_upload_by_module/session_file/'))
    if pair not in {'en_zh', 'zh_en'} or not approved_download or not spec.get('source_url', spec['url']).startswith('https://argos-net.com/v1/'):
        raise ValueError('Unsupported offline model manifest')
    target = output / pair
    marker = target / '.sha256'
    if marker.is_file() and marker.read_text().strip() == spec['sha256'] and (target / 'model/model.bin').is_file() and (target / 'sentencepiece.model').is_file():
        print(f'Model already verified: {pair}', flush=True)
        return
    print(f'Downloading pinned offline model: {pair}', flush=True)
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='newswire-model-') as scratch:
        scratch = Path(scratch)
        archive = scratch / 'model.zip'
        digest = hashlib.sha256()
        size = 0
        with httpx.stream('GET', spec['url'], timeout=120, follow_redirects=True) as response, archive.open('wb') as file:
            response.raise_for_status()
            for chunk in response.iter_bytes():
                size += len(chunk)
                if size > spec['bytes']:
                    raise ValueError('Offline model download exceeded its pinned size')
                digest.update(chunk)
                file.write(chunk)
        if size != spec['bytes'] or digest.hexdigest() != spec['sha256']:
            raise ValueError('Offline model checksum mismatch')
        staging = scratch / 'extracted'
        staging.mkdir()
        extracted_bytes = 0
        with zipfile.ZipFile(archive) as bundle:
            for info in bundle.infolist():
                parts = Path(info.filename).parts[1:]
                if not parts or info.is_dir():
                    continue
                if parts[0] not in {'model', 'sentencepiece.model', 'metadata.json', 'README.md', 'LICENSE'} and 'license' not in info.filename.lower():
                    continue
                destination = staging.joinpath(*parts)
                if not destination.resolve().is_relative_to(staging.resolve()):
                    raise ValueError('Unsafe offline model archive path')
                extracted_bytes += info.file_size
                if extracted_bytes > 250_000_000:
                    raise ValueError('Offline model archive is too large')
                destination.parent.mkdir(parents=True, exist_ok=True)
                with bundle.open(info) as source, destination.open('wb') as file:
                    shutil.copyfileobj(source, file)
        if not (staging / 'model/model.bin').is_file() or not (staging / 'sentencepiece.model').is_file():
            raise ValueError('Offline model archive is incomplete')
        (staging / '.sha256').write_text(spec['sha256'] + '\n')
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(staging, target)
    print(f'Offline model verified and installed: {pair}', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, default=Path(__file__).resolve().parent.parent / 'translation_models')
    args = parser.parse_args()
    specs = json.loads(MANIFEST.read_text())
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(install, spec, args.output_dir.resolve()) for spec in specs]
        for future in futures:
            future.result()


if __name__ == '__main__':
    main()
