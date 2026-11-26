# PP-OCRv6_tiny models

Offline text detection + recognition shared by the desktop and Android builds.
Both graphs run with ONNX Runtime on the CPU; no network access is involved.

| File | Role | Size | Source |
| --- | --- | --- | --- |
| `det.onnx` | DBNet-style text detection | 1.7 MB | [PaddlePaddle/PP-OCRv6_tiny_det_onnx](https://hf-mirror.com/PaddlePaddle/PP-OCRv6_tiny_det_onnx) |
| `rec.onnx` | CTC text recognition (49 languages) | 4.3 MB | [PaddlePaddle/PP-OCRv6_tiny_rec_onnx](https://hf-mirror.com/PaddlePaddle/PP-OCRv6_tiny_rec_onnx) |
| `ppocr_keys.txt` | 6,904-character dictionary | 27 KB | `PostProcess.character_dict` from the rec `inference.yml` |

Models are published by PaddlePaddle under the Apache-2.0 license. The
`inference.yml` files used to derive the preprocessing constants (ImageNet
mean/std for detection, `(x/255 - 0.5)/0.5` for recognition) are not shipped in
the APK.

The desktop Python engine (`enghelper/ppocr.py`) and the Android `PpOcrEngine.java`
mirror the PaddleX post-processing: threshold 0.2, box
score 0.4, unclip ratio 1.4, greedy CTC decoding with a blank at index 0 and a
space at index 6,905.
