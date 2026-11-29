"""Check each role-specific executable, input, allocation stream and packed pixel plane."""
import gzip
from contextlib import ExitStack
import hashlib
import json
import re
from layout import BASE, SDK, PROFILES, read, require, inventory, sha


def packed(path, count, base_path=None):
    h = hashlib.sha256()
    size = 0
    with ExitStack() as streams:
        f = streams.enter_context(gzip.open(path,'rb'))
        base = streams.enter_context(gzip.open(base_path,'rb')) if base_path else None
        while chunk := f.read(1 << 20):
            if base is not None:
                expected = base.read(len(chunk))
                require(len(expected) == len(chunk), f'{base_path}: truncated base framebuffer stream')
                if expected != chunk:
                    offset = size + next(i for i,(x,y) in enumerate(zip(expected,chunk)) if x!=y)
                    frame,byte = divmod(offset,count//288)
                    raise ValueError(f'{path}: differs from frozen base pixels at frame {frame}, packed byte {byte}')
            size += len(chunk)
            require(size <= count, f'{path}: extra framebuffer data')
            h.update(chunk)
        if base is not None:
            require(not base.read(1), f'{base_path}: extra framebuffer data')
    require(size == count, f'{path}: truncated framebuffer data')
    return h.hexdigest()


def frozen_pixels(actual, expected, label):
    require(actual == expected, f'{label}: differs from frozen base pixels')


def check_executable(executable, name, row, source, input_hash, build_pin):
    expected = dict(board=name, git=source, sdk=SDK, input_sha256=input_hash,
                    binary_sha256=sha(executable))
    require(build_pin == expected, f'{executable.name}: executable differs from independent board build pin')
    binary = executable.read_bytes()
    for value in (source, SDK, input_hash, name):
        require(value.encode()+b'\0' in binary, f'{executable.name}: missing compiled identity')
    for key in ('git', 'sdk', 'input_sha256', 'binary_sha256'):
        require(row[key] == expected[key], f'{executable.name}: result differs from build pin')


def profile_row(root, label, row, source, input_hash, build_pin, base_path=None):
    name = label.split('-',1)[1]
    check_executable(root/'bin'/label, name, row, source, input_hash, build_pin)
    tsv = root/(label + '.tsv')
    paint = root/(label + '.paint.requests')
    require(sha(tsv) == row['rows_and_allocations'] and sha(paint) == row['paint_allocations'],
            f'{label}: rows or allocations differ')
    lines = tsv.read_text().splitlines()
    geom = lines[0].split()
    dims = (792,528) if name=='X3' else (768,552) if name=='EEGO_A4' else (800,480)
    require(geom[0]=='geometry' and tuple(map(int,geom[1:3]))==dims, f'{label}: wrong profile geometry')
    sections=[tuple(map(int,line.split('\t')[1:4])) for line in lines if line.startswith('section\t')]
    require(sections == [(h,s,f) for h in range(2) for s in range(6) for f in range(2)], f'{label}: wrong sections')
    row_lines=[line.split()[1:] for line in lines if line.startswith('requests')]
    ops = re.compile('[nmrca][0-9]+')
    require(len(row_lines)==24 and all(ops.fullmatch(op) for v in row_lines for op in v),
            f'{label}: invalid preparation request records')
    count = 0
    entries = paint.read_text().splitlines()
    require(len(entries) == row['frames'] == 288, f'{label}: missing paint frames')
    for line in entries:
        n,*requests = line.split()
        require(int(n)==len(requests) and all(ops.fullmatch(op) for op in requests), f'{label}: invalid paint requests')
        count += int(n)
    size = dims[0]*dims[1]//8*288
    digest = packed(root/(label+'.pixels.gz'),size,base_path)
    require(row['pixels']==digest and row['pixel_bytes']==size and row['allocations']==count,
            f'{label}: packed pixels or paint count disagree with summary')
    return dict(pixels=digest, frames=288, pixel_bytes=size, rows_and_allocations=sha(tsv),
                preparation_requests=sum(map(len,row_lines)), paint_allocations=sha(paint), paint_requests=count)


def verify_profiles(root, tip, frozen_path, build_pins):
    inventory((p.name.removesuffix('-result.json') for p in root.glob('*-result.json')), PROFILES,root)
    labels={r+'-'+b for b in PROFILES for r in ('base','tip')}
    inventory(build_pins, labels | {'negative-tip-X3'}, 'independent executable pins')
    inventory([p.name for p in (root/'bin').iterdir()],labels,root/'bin')
    for ext in ('.tsv','.paint.requests','.pixels.gz'):
        inventory([p.name.removesuffix(ext) for p in root.glob('*'+ext)], labels,ext)
    manifest = read(root/'manifest.json')
    inventory(manifest['profiles'],PROFILES,'profile build manifest')
    inventory(manifest['roles'],('base','tip'),'profile roles')
    pins = read(root/'tools/pins.json')
    require(manifest['pins']==pins and pins['tip']==tip and pins['base']==BASE and pins['sdk']==SDK, 'wrong profile pins')
    inputs = {str(p.relative_to(root/'tools')):sha(p) for p in (root/'tools').rglob('*')
              if p.is_file() and '__pycache__' not in p.parts and p.name not in ('pins.json','frozen-base.json','README.md')}
    encoded = json.dumps(inputs,sort_keys=True,separators=(',',':')).encode()
    require(inputs==manifest['inputs'] and hashlib.sha256(encoded).hexdigest()==pins['input_sha256']
            =='c39f4cde17fb4f2f4f83ad927b683777f708c1994a07e7540fbfeb6b83c221d7',
            'profile generator differs from the independent base-only freeze')
    freeze_hash = '714ebee8639540f802f757f42d230d10bd4e9c11fda76e8f5a9455df7aec917a'
    require(sha(frozen_path)==freeze_hash==pins['frozen_base_sha256']==sha(root/'tools/frozen-base.json'),
            'base-only profile freeze differs from pinned digest')
    frozen = read(frozen_path)
    inventory(frozen,PROFILES,'frozen profile list')
    require(frozen == read(root/'tools/frozen-base.json'), 'frozen profile anchors differ')
    result = {}
    binaries = set()
    for name in PROFILES:
        data = read(root/(name+'-result.json'))
        inventory(data,('base','tip'),name)
        for role,source in [('base',BASE),('tip',tip)]:
            row = profile_row(root,role+'-'+name,data[role],source,pins['input_sha256'],build_pins[role+'-'+name],
                              root/('base-'+name+'.pixels.gz') if role=='tip' else None)
            frozen_pixels(row['pixels'],frozen[name],f'{name}/{role}')
            digest = data[role]['binary_sha256']
            require(digest not in binaries, f'{name}/{role}: reused executable')
            binaries.add(digest)
            if role == 'base':
                result[name] = row
            else:
                require(result[name]==row, f'{name}: changed profile observations')
        result[name]['binaries'] = {role:data[role]['binary_sha256'] for role in ('base','tip')}
    negative = read(root/'negative.json')
    require(negative['profile']=='X3' and negative['expected']==frozen['X3'], 'incorrect mutant reference')
    mutant = profile_row(root/'negative','tip-X3',negative['mutant'],tip,pins['input_sha256'],build_pins['negative-tip-X3'])
    require(negative['mutant']['binary_sha256'] not in binaries and mutant['pixels']!=frozen['X3']
            and mutant['rows_and_allocations']==result['X3']['rows_and_allocations'],
            'X3 candidate paint mutation must change packed pixels with the same row transcript')
    require(negative['returncode']==1 and mutant['paint_allocations']==result['X3']['paint_allocations'],
            'invalid candidate-only paint negative')
    try:
        packed(root/'negative/tip-X3.pixels.gz',mutant['pixel_bytes'],root/'base-X3.pixels.gz')
    except ValueError as exc:
        match = re.search(r'at frame (\d+), packed byte (\d+)',str(exc))
        require(match and negative['stderr'].startswith('pixel mismatch frame %s byte %s:' % match.groups()),
                'stored negative result disagrees with the first differing packed byte')
    else:
        raise ValueError('candidate-only paint mutation unexpectedly matched the complete base framebuffer stream')
    return result
