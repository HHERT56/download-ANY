# down any (Standalone GUI v2)

واجهة رسومية كاملة لأداة `dn-cli` تدعم **ملفاً تنفيذياً واحداً** على Ubuntu/Kali (`.AppImage`) وعلى Windows (`.exe`)، وتقوم تلقائياً بتثبيت الأدوات الأساسية (`aria2c`, `ffmpeg`, `yt-dlp`, `git`, `curl`, `wget`, `node/deno`) عند أول تشغيل دون تدخل يدوي (سوى طلب صلاحية النظام عبر `pkexec` أو `winget` عند الحاجة).

## بناء الملف الواحد

### Ubuntu / Debian / Kali (`down any.AppImage`)
```bash
sudo apt-get install -y python3-tk aria2 curl wget git ffmpeg nodejs
chmod +x build_appimage.sh
./build_appimage.sh
```
الناتج: ملف واحد مستقل هو `down any.AppImage` يحتوي التطبيق والأدوات الأساسية داخله، كما يتحقق عند التشغيل من أي أداة ناقصة ويثبّتها تلقائياً عبر `pkexec`.

### Windows (`down any.exe`)
شغّل:
```bat
build_windows.bat
```
- إذا وضعت ملفات `aria2c.exe`, `ffmpeg.exe`, `yt-dlp.exe` داخل مجلد `tools\` قبل البناء، ستُدمج تلقائياً داخل ملف `dist\down any.exe` الواحد.
- إذا لم يوجد مجلد `tools\`، سيبني ملف `down any.exe` واحد أيضاً، وعند أول تشغيل سيثبّت الأدوات الناقصة تلقائياً عبر `winget`.
