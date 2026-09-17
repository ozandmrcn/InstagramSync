import pathlib, zipfile
p = pathlib.Path('synceddata/index.html')
print('index.html exists:', p.exists())
if p.exists():
    content = p.read_text(encoding='utf-8')
    profiles = ['bathbowl47', 'justozan47', 'ozan_dmrcn']
    for prof in profiles:
        print(prof, 'mevcut:', prof in content)
    print('Clear button:', 'Filtreyi Temizle' in content)
    print('Profile cards:', 'profile-card' in content)

raw_dir = pathlib.Path('synceddata/raw')
print('raw exists:', raw_dir.exists())
if raw_dir.exists():
    files = list(raw_dir.glob('*.zip'))
    print('Raw ZIP count:', len(files))
    for f in files:
        with zipfile.ZipFile(f) as zf:
            media = [n for n in zf.namelist() if any(n.lower().endswith(ext) for ext in ['.jpg','.jpeg','.png','.mp4','.gif','.mp3','.aac'])]
            print('  ', f.name, ':', len(media), 'medya dosyasi (medyasiz olmali)')
