# فحص ملفات Swift قبل البناء

[English](README.md) · [تحميل الإصدار](https://github.com/abdallah-mosulhy/swiftpin-ci/releases/tag/v1.0.0)

قد تجد ملف `Package.resolved` على جهازك ويفشل البناء في Xcode Cloud لأن الملف الذي يحتاج إليه الـ workspace موجود في مسار آخر أو لأن Git يتجاهله. تقارن الأداة الملف في آخر التزام محلي بالنسخة المجهزة للالتزام التالي والنسخة الموجودة على القرص.

جرّب حالة مصطنعة دون Xcode. تحتاج إلى Python 3.10 أو أحدث وGit.

```sh
git clone https://github.com/abdallah-mosulhy/swiftpin-ci.git
cd swiftpin-ci
python3 demo.py
```

ينشئ المثال مستودعًا مؤقتًا ويحذفه بعد العرض. سترى ملفًا محفوظًا في جذر المستودع، بينما ملف مساحة العمل تجاهله السطر الأول في `.gitignore`.

## فحص مشروعك

نزّل [ملف الأداة](https://github.com/abdallah-mosulhy/swiftpin-ci/releases/download/v1.0.0/swiftpin_ci.py) وشغّله من جذر المستودع. اختر الأمر المناسب لطريقة البناء الفعلية.

```sh
python3 swiftpin_ci.py --workspace Notes.xcworkspace
python3 swiftpin_ci.py --project App/Notes.xcodeproj
python3 swiftpin_ci.py --package .
python3 swiftpin_ci.py --file Custom/Package.resolved
```

- استخدم `--repo` لتحديد جذر مستودع آخر، واكتب المسارات بالنسبة إليه.
- يعرض `--head-only` حالة الملفات في الالتزام الحالي فقط. هذا مفيد عند فحص نسخة البناء الآلي.
- أضف `--json` للحصول على تقرير برمجي. رمز الخروج صفر للنجاح، وواحد لوجود ملاحظة، واثنان لتعذّر الفحص أو خطأ في الخيارات.
- يوضح `staged-only` أن الملف جاهز للالتزام التالي لكنه غائب من الالتزام الحالي. يشير `ignored` إلى قاعدة تجاهل الملف وقد يظهر رقم سطرها.

إذا كنت تتوقع تطابق إصدارات المكتبات المشتركة بين حزمتين فاستعمل الأمر التالي.

```sh
python3 swiftpin_ci.py --head-only --package . --project Notes.xcodeproj --align
```

يقارن الخيار المكتبات المشتركة فقط في ملفات الالتزام الحالي. قد يكون اختلاف الإصدارات مقصودًا بين التطبيقات المستقلة. راجع سبب الاختلاف قبل نقل أي ملف. تظهر المسارات وأسماء المكتبات المختلفة في التقرير، فراجعها قبل مشاركته.

تقرأ الأداة ملفات الإصدارات 1 و2 و3 حتى 4 ميجابايت لكل ملف، ولا تعدّل مشروعك أو تشغّل Swift. فحص بنية الملف وموقعه لا يضمن نجاح البناء. شغّل الاختبارات عبر `python3 -m unittest -v`.
