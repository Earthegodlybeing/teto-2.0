# Teto 2.0 forensic codebase size audit

- **Measured:** 2026-11-23 (local filesystem walk of `C:\dev\teto2`).
- **Method:** recursive `os.walk`, file logical sizes from `stat().st_size`; no symlink-following. No files were modified except this report.
- **Scope:** `C:\dev\teto2` only. The requested report was written after the baseline walk and is excluded from baseline totals; current tree includes this report (41,903 bytes), so the current logical file sum is 9,081,633,653 bytes across 54,280 files.

## Executive measurements

- Files: **54,279**; directories observed by walk: **5,596** (Explorer stated 5,593).
- Logical total: **9,081,591,750 bytes** (9.082 GB decimal, 8.455 GiB). Explorer reported 9,081,591,709 bytes; measured difference: **+41 bytes**.
- Allocated “size on disk” was not independently queried; it depends on filesystem cluster allocation/compression and is not the sum of logical lengths.
- Python files: **17,140**, **255,867,389 bytes** (0.256 GB decimal, 0.238 GiB).
- Python lines: **7,095,237** physical text lines as decoded and split by line boundaries; blank **1,135,391**, comment-only (line begins with `#` after whitespace) **402,604**, remaining **5,557,242**.
- Non-Python files: **37,139**, **8,825,724,361 bytes** (8.826 GB decimal, 8.219 GiB).
- AST totals over all parseable `.py` files: modules **17,140**, `__init__.py` package files **16,142**, classes **38,476**, function/async-function definitions **316,087** (includes methods), direct class methods **188,398**. Parse failures: **0**. These totals include dependencies, tests, generated deployment copies and project code.
- **Conclusion:** “approximately 9 GB of pure Python source” is inaccurate. All `.py` files together are about 0.256 GB decimal; about **2.82%** of total bytes. Most storage is native dependency binaries and model assets.

## Extension breakdown

Sizes are logical bytes; extensions are lowercased; extensionless files are included. Percent uses measured total bytes.

| Extension | Files | Bytes | % total |
|---|---:|---:|---:|
| `.dll` | 489 | 5,357,775,342 | 58.996% |
| `.onnx` | 10 | 715,002,152 | 7.873% |
| `.lib` | 145 | 703,122,924 | 7.742% |
| `.pt` | 2 | 370,692,181 | 4.082% |
| `.index` | 2 | 368,614,678 | 4.059% |
| `.pyd` | 540 | 312,276,116 | 3.439% |
| `.py` | 17,140 | 255,867,389 | 2.817% |
| `.pyc` | 17,105 | 232,840,120 | 2.564% |
| `.pth` | 8 | 201,358,164 | 2.217% |
| `.pak` | 61 | 138,449,343 | 1.525% |
| `.wav` | 167 | 124,745,968 | 1.374% |
| `.exe` | 168 | 67,135,434 | 0.739% |
| `[extensionless]` | 2,447 | 35,414,373 | 0.390% |
| `.bin` | 3 | 31,359,294 | 0.345% |
| `.h` | 8,709 | 30,839,812 | 0.340% |
| `.png` | 1,303 | 22,062,953 | 0.243% |
| `.json` | 177 | 16,508,260 | 0.182% |
| `.qm` | 314 | 16,434,356 | 0.181% |
| `.dat` | 27 | 12,310,618 | 0.136% |
| `.pyi` | 971 | 10,363,256 | 0.114% |
| `.npy` | 63 | 7,788,419 | 0.086% |
| `.npz` | 28 | 6,968,954 | 0.077% |
| `.qmltypes` | 108 | 4,713,720 | 0.052% |
| `.qml` | 1,062 | 4,437,806 | 0.049% |
| `.csv` | 95 | 4,310,214 | 0.047% |
| `.txt` | 343 | 3,337,631 | 0.037% |
| `.chm` | 1 | 2,642,781 | 0.029% |
| `.nbc` | 40 | 2,591,562 | 0.029% |
| `.pyx` | 84 | 2,491,348 | 0.027% |
| `.c` | 151 | 1,708,252 | 0.019% |
| `.pem` | 20 | 1,601,980 | 0.018% |
| `.md` | 271 | 1,445,924 | 0.016% |
| `.obj` | 4 | 1,382,546 | 0.015% |
| `.pxd` | 328 | 1,315,759 | 0.014% |
| `.log` | 26 | 1,105,870 | 0.012% |
| `.xsl` | 14 | 892,013 | 0.010% |
| `.yaml` | 191 | 885,217 | 0.010% |
| `.xml` | 104 | 871,786 | 0.010% |
| `.ora` | 2 | 687,882 | 0.008% |
| `.cuh` | 54 | 630,689 | 0.007% |
| `.pxi` | 28 | 597,905 | 0.007% |
| `.cpp` | 74 | 517,233 | 0.006% |
| `.tp` | 24 | 474,896 | 0.005% |
| `.jpg` | 3 | 347,797 | 0.004% |
| `.hpp` | 33 | 329,123 | 0.004% |
| `.cmake` | 37 | 321,697 | 0.004% |
| `.jsonl` | 25 | 310,995 | 0.003% |
| `.dylib` | 1 | 236,064 | 0.003% |
| `.gz` | 116 | 231,230 | 0.003% |
| `.flac` | 1 | 223,912 | 0.002% |
| `.sav` | 47 | 211,903 | 0.002% |
| `.arff` | 16 | 210,729 | 0.002% |
| `.bz2` | 15 | 204,094 | 0.002% |
| `.sh` | 70 | 186,566 | 0.002% |
| `.a` | 115 | 183,380 | 0.002% |
| `.uid` | 8 | 170,521 | 0.002% |
| `.ico` | 3 | 153,178 | 0.002% |
| `.mesh` | 1 | 128,684 | 0.001% |
| `.ps1` | 6 | 113,295 | 0.001% |
| `.metainfo` | 12 | 112,234 | 0.001% |
| `.rst` | 26 | 108,973 | 0.001% |
| `.sqlite3` | 1 | 106,496 | 0.001% |
| `.html` | 16 | 92,505 | 0.001% |
| `.f90` | 157 | 81,376 | 0.001% |
| `.mat` | 110 | 70,153 | 0.001% |
| `.apache` | 6 | 61,044 | 0.001% |
| `.nbi` | 12 | 52,564 | 0.001% |
| `.gif` | 9 | 49,618 | 0.001% |
| `.icns` | 1 | 47,064 | 0.001% |
| `.build` | 29 | 45,801 | 0.001% |
| `.js` | 10 | 38,100 | 0.000% |
| `.lgpl` | 2 | 34,590 | 0.000% |
| `.f` | 63 | 32,488 | 0.000% |
| `.i` | 1 | 29,928 | 0.000% |
| `.1` | 4 | 28,394 | 0.000% |
| `.lark` | 4 | 28,316 | 0.000% |
| `.third-party` | 1 | 26,891 | 0.000% |
| `.fits` | 3 | 25,920 | 0.000% |
| `.sample` | 14 | 25,827 | 0.000% |
| `.htm` | 14 | 25,161 | 0.000% |
| `.g4` | 6 | 24,504 | 0.000% |
| `.pkl` | 23 | 19,490 | 0.000% |
| `.rng` | 1 | 19,046 | 0.000% |
| `.cfg` | 10 | 18,873 | 0.000% |
| `.css` | 3 | 18,629 | 0.000% |
| `.interp` | 2 | 18,040 | 0.000% |
| `.tlb` | 4 | 16,112 | 0.000% |
| `.al` | 32 | 15,180 | 0.000% |
| `.cu` | 8 | 14,391 | 0.000% |
| `.thirdparty` | 1 | 12,786 | 0.000% |
| `.mjs` | 2 | 11,312 | 0.000% |
| `.diff` | 2 | 10,986 | 0.000% |
| `.idl` | 5 | 10,492 | 0.000% |
| `.gzip` | 10 | 8,186 | 0.000% |
| `.bsd` | 6 | 8,064 | 0.000% |
| `.xz` | 11 | 7,556 | 0.000% |
| `.bmp` | 3 | 7,030 | 0.000% |
| `.lzma` | 10 | 6,934 | 0.000% |
| `.rc` | 1 | 6,474 | 0.000% |
| `.ini` | 9 | 6,183 | 0.000% |
| `.bat` | 8 | 5,676 | 0.000% |
| `.pyf` | 15 | 5,284 | 0.000% |
| `.msgpack` | 1 | 5,225 | 0.000% |
| `.ani` | 1 | 4,362 | 0.000% |
| `.yml` | 3 | 4,208 | 0.000% |
| `.template` | 2 | 3,509 | 0.000% |
| `.nc` | 3 | 3,432 | 0.000% |
| `.pys` | 5 | 3,297 | 0.000% |
| `.spec` | 1 | 3,280 | 0.000% |
| `.b99` | 2 | 3,044 | 0.000% |
| `.cc` | 1 | 2,866 | 0.000% |
| `.perl` | 2 | 2,767 | 0.000% |
| `.fish` | 1 | 2,255 | 0.000% |
| `.km` | 1 | 2,245 | 0.000% |
| `.asp` | 5 | 2,194 | 0.000% |
| `.lnk` | 1 | 1,948 | 0.000% |
| `.a99` | 2 | 1,752 | 0.000% |
| `.typed` | 129 | 1,610 | 0.000% |
| `.scm` | 1 | 1,378 | 0.000% |
| `.sct` | 1 | 1,098 | 0.000% |
| `.g2p` | 6 | 1,059 | 0.000% |
| `.zip` | 2 | 1,015 | 0.000% |
| `.pyw` | 3 | 962 | 0.000% |
| `.ptx` | 1 | 947 | 0.000% |
| `.vbs` | 3 | 941 | 0.000% |
| `.list` | 1 | 776 | 0.000% |
| `.tmpl` | 4 | 712 | 0.000% |
| `.tokens` | 2 | 584 | 0.000% |
| `.word` | 2 | 452 | 0.000% |
| `.pickle` | 1 | 442 | 0.000% |
| `.mod` | 1 | 412 | 0.000% |
| `.pc` | 2 | 396 | 0.000% |
| `.bzl` | 1 | 362 | 0.000% |
| `.f95` | 2 | 288 | 0.000% |
| `.z` | 6 | 246 | 0.000% |
| `.frag` | 2 | 214 | 0.000% |
| `.in` | 1 | 210 | 0.000% |
| `.bazel` | 1 | 108 | 0.000% |
| `.gdb` | 1 | 106 | 0.000% |
| `.tag` | 1 | 43 | 0.000% |
| `.inc` | 2 | 34 | 0.000% |
| `.len` | 3 | 12 | 0.000% |
| `.whl` | 2 | 0 | 0.000% |

## Largest files

| Rank | Path | Bytes | GB |
|---:|---|---:|---:|
| 1 | `.venv_rvc\Lib\site-packages\torch\lib\torch_cuda.dll` | 1,209,313,280 | 1.209 |
| 2 | `.venv_rvc\Lib\site-packages\torch\lib\cudnn_cnn_infer64_8.dll` | 602,384,936 | 0.602 |
| 3 | `.venv_rvc\Lib\site-packages\torch\lib\dnnl.lib` | 558,306,484 | 0.558 |
| 4 | `.venv_rvc\Lib\site-packages\torch\lib\cublasLt64_11.dll` | 544,070,144 | 0.544 |
| 5 | `.venv_rvc\Lib\site-packages\rvc_python\base_model\rmvpe.onnx` | 361,688,443 | 0.362 |
| 6 | `voice_models\teto_utau.index` | 352,124,219 | 0.352 |
| 7 | `voice_models\kokoro-v1.0.onnx` | 325,532,387 | 0.326 |
| 8 | `.venv_rvc\Lib\site-packages\torch\lib\cusolver64_11.dll` | 298,449,920 | 0.298 |
| 9 | `.venv_rvc\Lib\site-packages\torch\lib\cufft64_10.dll` | 279,878,656 | 0.280 |
| 10 | `.venv_rvc\Lib\site-packages\torch\lib\cusparse64_11.dll` | 277,443,584 | 0.277 |
| 11 | `.venv_rvc\Lib\site-packages\torch\lib\torch_cpu.dll` | 251,570,176 | 0.252 |
| 12 | `.venv\Lib\site-packages\PySide6\Qt6WebEngineCore.dll` | 203,489,592 | 0.203 |
| 13 | `.venv_rvc\Lib\site-packages\rvc_python\base_model\hubert_base.pt` | 189,507,909 | 0.190 |
| 14 | `.venv_rvc\Lib\site-packages\torch\lib\cusolverMg64_11.dll` | 182,037,504 | 0.182 |
| 15 | `.venv_rvc\Lib\site-packages\rvc_python\base_model\rmvpe.pt` | 181,184,272 | 0.181 |
| 16 | `.venv_rvc\Lib\site-packages\torch\lib\cudnn_adv_infer64_8.dll` | 130,224,168 | 0.130 |
| 17 | `.venv_rvc\Lib\site-packages\torch\lib\cudnn_adv_train64_8.dll` | 121,318,440 | 0.121 |
| 18 | `.venv_rvc\Lib\site-packages\llvmlite\binding\llvmlite.dll` | 120,369,664 | 0.120 |
| 19 | `.venv_rvc\Lib\site-packages\torch\lib\cudnn_ops_infer64_8.dll` | 96,301,608 | 0.096 |
| 20 | `.venv_rvc\Lib\site-packages\torch\lib\cudnn_cnn_train64_8.dll` | 95,406,632 | 0.095 |
| 21 | `.venv_rvc\Lib\site-packages\torchcrepe\assets\full.pth` | 88,991,291 | 0.089 |
| 22 | `.venv_rvc\Lib\site-packages\torch\lib\cublas64_11.dll` | 88,668,160 | 0.089 |
| 23 | `.venv\Lib\site-packages\PySide6\resources\qtwebengine_devtools_resources.debug.pak` | 75,843,657 | 0.076 |
| 24 | `.venv_rvc\Lib\site-packages\torch\lib\cudnn_ops_train64_8.dll` | 74,290,216 | 0.074 |
| 25 | `.venv_rvc\Lib\site-packages\torch\lib\curand64_10.dll` | 65,375,744 | 0.065 |
| 26 | `.venv_voice\Lib\site-packages\ctranslate2\ctranslate2.dll` | 59,297,792 | 0.059 |
| 27 | `voice_models\teto.pth` | 55,228,197 | 0.055 |
| 28 | `voice_models\teto_utau.pth` | 55,175,679 | 0.055 |
| 29 | `.venv_rvc\Lib\site-packages\torch\lib\nvrtc64_112_0.dll` | 40,629,248 | 0.041 |
| 30 | `.venv_rvc\Lib\site-packages\torch\lib\libprotoc.lib` | 39,640,160 | 0.040 |
| 31 | `.venv_rvc\Lib\site-packages\torch\lib\libprotobuf.lib` | 37,787,236 | 0.038 |
| 32 | `.venv_rvc\Lib\site-packages\numpy\.libs\libopenblas.FB5AE2TYXYH2IJRDKGDGQ3XBKLKTF43H.gfortran-win_amd64.dll` | 35,695,412 | 0.036 |
| 33 | `.venv_rvc\Lib\site-packages\parselmouth.cp310-win_amd64.pyd` | 33,037,824 | 0.033 |
| 34 | `.venv_rvc\Lib\site-packages\torch\lib\torch_cpu.lib` | 28,602,118 | 0.029 |
| 35 | `voice_models\voices-v1.0.bin` | 28,214,398 | 0.028 |
| 36 | `.venv_rvc\Lib\site-packages\faiss_cpu.libs\openblas-34e6e391ae70f97921193cc485380a5a.dll` | 28,184,576 | 0.028 |
| 37 | `voice_models\speaker\wespeaker_en_voxceleb_resnet34.onnx` | 26,534,365 | 0.027 |
| 38 | `.venv\Scripts\ruff.exe` | 26,332,672 | 0.026 |
| 39 | `.venv_rvc\Lib\site-packages\torch\lib\kineto.lib` | 21,289,950 | 0.021 |
| 40 | `.venv\Lib\site-packages\PySide6\opengl32sw.dll` | 20,639,544 | 0.021 |
| 41 | `.venv_voice\Lib\site-packages\numpy.libs\libscipy_openblas64_-ed4f167a5330424524f45258e7ca2c8d.dll` | 20,589,056 | 0.021 |
| 42 | `.venv_kokoro\Lib\site-packages\numpy.libs\libscipy_openblas64_-13e2df515630b4a41f92893938845698.dll` | 20,390,912 | 0.020 |
| 43 | `.venv_rvc\Lib\site-packages\scipy.libs\libscipy_openblas-f07f5a5d207a3a47104dca54d6d0c86a.dll` | 20,155,392 | 0.020 |
| 44 | `.venv_voice\Lib\site-packages\onnxruntime\capi\onnxruntime_pybind11_state.pyd` | 19,998,048 | 0.020 |
| 45 | `.venv_voice\Lib\site-packages\av.libs\avcodec-63-2756d4fffb772585dcdece87427716a4.dll` | 19,569,664 | 0.020 |
| 46 | `.venv_kokoro\Lib\site-packages\onnxruntime\capi\onnxruntime_pybind11_state.pyd` | 19,301,960 | 0.019 |
| 47 | `.venv_voice\Lib\site-packages\onnxruntime\capi\onnxruntime.dll` | 19,288,928 | 0.019 |
| 48 | `.venv_rvc\Lib\site-packages\av.libs\avcodec-62-0f4d449c1bbaaa5eeb9f8a10b4cc7e85.dll` | 19,213,824 | 0.019 |
| 49 | `.venv_voice\Lib\site-packages\sherpa_onnx\lib\onnxruntime.dll` | 17,799,168 | 0.018 |
| 50 | `.venv_voice\Scripts\onnxruntime.dll` | 17,799,168 | 0.018 |

## Largest directories

Recursive logical size, each file counted once per ancestor directory. Only directory paths are listed.

| Rank | Directory | Bytes | GB |
|---:|---|---:|---:|
| 1 | `.venv_rvc` | 6,730,355,882 | 6.730 |
| 2 | `.venv_rvc\Lib\site-packages` | 6,726,432,923 | 6.726 |
| 3 | `.venv_rvc\Lib` | 6,726,432,923 | 6.726 |
| 4 | `.venv_rvc\Lib\site-packages\torch` | 5,181,128,874 | 5.181 |
| 5 | `.venv_rvc\Lib\site-packages\torch\lib` | 5,099,164,114 | 5.099 |
| 6 | `voice_models` | 859,635,656 | 0.860 |
| 7 | `.venv` | 787,200,951 | 0.787 |
| 8 | `.venv\Lib\site-packages` | 756,468,680 | 0.756 |
| 9 | `.venv\Lib` | 756,468,680 | 0.756 |
| 10 | `.venv_rvc\Lib\site-packages\rvc_python` | 732,936,356 | 0.733 |
| 11 | `.venv_rvc\Lib\site-packages\rvc_python\base_model` | 732,380,624 | 0.732 |
| 12 | `.venv\Lib\site-packages\PySide6` | 678,533,140 | 0.679 |
| 13 | `.venv_voice` | 344,207,083 | 0.344 |
| 14 | `.venv_voice\Lib\site-packages` | 318,762,424 | 0.319 |
| 15 | `.venv_voice\Lib` | 318,762,424 | 0.319 |
| 16 | `.venv_kokoro` | 193,769,247 | 0.194 |
| 17 | `.venv_kokoro\Lib\site-packages` | 192,122,916 | 0.192 |
| 18 | `.venv_kokoro\Lib` | 192,122,916 | 0.192 |
| 19 | `logs` | 130,880,427 | 0.131 |
| 20 | `.venv_rvc\Lib\site-packages\llvmlite` | 121,470,692 | 0.121 |
| 21 | `.venv_rvc\Lib\site-packages\llvmlite\binding` | 120,645,000 | 0.121 |
| 22 | `.venv_rvc\Lib\site-packages\scipy` | 116,416,158 | 0.116 |
| 23 | `.venv\Lib\site-packages\PySide6\resources` | 106,294,359 | 0.106 |
| 24 | `.venv_rvc\Lib\site-packages\torchcrepe` | 91,042,578 | 0.091 |
| 25 | `.venv_rvc\Lib\site-packages\torchcrepe\assets` | 90,953,654 | 0.091 |
| 26 | `logs\listen4` | 72,479,295 | 0.072 |
| 27 | `.venv_voice\Lib\site-packages\av.libs` | 67,240,448 | 0.067 |
| 28 | `.venv_rvc\Lib\site-packages\av.libs` | 65,061,888 | 0.065 |
| 29 | `logs\listen4\grid` | 63,184,157 | 0.063 |
| 30 | `.venv_voice\Lib\site-packages\ctranslate2` | 62,713,994 | 0.063 |

## Model and media assets

Largest files among model, audio, native-binary and archive extensions requested or commonly associated with models. Full inventory is the extension table and the largest-file list; this table lists all matching files over 1 MiB.

| Path | Type | Bytes |
|---|---|---:|
| `.venv_rvc\Lib\site-packages\torch\lib\torch_cuda.dll` | `.dll` | 1,209,313,280 |
| `.venv_rvc\Lib\site-packages\torch\lib\cudnn_cnn_infer64_8.dll` | `.dll` | 602,384,936 |
| `.venv_rvc\Lib\site-packages\torch\lib\dnnl.lib` | `.lib` | 558,306,484 |
| `.venv_rvc\Lib\site-packages\torch\lib\cublasLt64_11.dll` | `.dll` | 544,070,144 |
| `.venv_rvc\Lib\site-packages\rvc_python\base_model\rmvpe.onnx` | `.onnx` | 361,688,443 |
| `voice_models\teto_utau.index` | `.index` | 352,124,219 |
| `voice_models\kokoro-v1.0.onnx` | `.onnx` | 325,532,387 |
| `.venv_rvc\Lib\site-packages\torch\lib\cusolver64_11.dll` | `.dll` | 298,449,920 |
| `.venv_rvc\Lib\site-packages\torch\lib\cufft64_10.dll` | `.dll` | 279,878,656 |
| `.venv_rvc\Lib\site-packages\torch\lib\cusparse64_11.dll` | `.dll` | 277,443,584 |
| `.venv_rvc\Lib\site-packages\torch\lib\torch_cpu.dll` | `.dll` | 251,570,176 |
| `.venv\Lib\site-packages\PySide6\Qt6WebEngineCore.dll` | `.dll` | 203,489,592 |
| `.venv_rvc\Lib\site-packages\rvc_python\base_model\hubert_base.pt` | `.pt` | 189,507,909 |
| `.venv_rvc\Lib\site-packages\torch\lib\cusolverMg64_11.dll` | `.dll` | 182,037,504 |
| `.venv_rvc\Lib\site-packages\rvc_python\base_model\rmvpe.pt` | `.pt` | 181,184,272 |
| `.venv_rvc\Lib\site-packages\torch\lib\cudnn_adv_infer64_8.dll` | `.dll` | 130,224,168 |
| `.venv_rvc\Lib\site-packages\torch\lib\cudnn_adv_train64_8.dll` | `.dll` | 121,318,440 |
| `.venv_rvc\Lib\site-packages\llvmlite\binding\llvmlite.dll` | `.dll` | 120,369,664 |
| `.venv_rvc\Lib\site-packages\torch\lib\cudnn_ops_infer64_8.dll` | `.dll` | 96,301,608 |
| `.venv_rvc\Lib\site-packages\torch\lib\cudnn_cnn_train64_8.dll` | `.dll` | 95,406,632 |
| `.venv_rvc\Lib\site-packages\torchcrepe\assets\full.pth` | `.pth` | 88,991,291 |
| `.venv_rvc\Lib\site-packages\torch\lib\cublas64_11.dll` | `.dll` | 88,668,160 |
| `.venv_rvc\Lib\site-packages\torch\lib\cudnn_ops_train64_8.dll` | `.dll` | 74,290,216 |
| `.venv_rvc\Lib\site-packages\torch\lib\curand64_10.dll` | `.dll` | 65,375,744 |
| `.venv_voice\Lib\site-packages\ctranslate2\ctranslate2.dll` | `.dll` | 59,297,792 |
| `voice_models\teto.pth` | `.pth` | 55,228,197 |
| `voice_models\teto_utau.pth` | `.pth` | 55,175,679 |
| `.venv_rvc\Lib\site-packages\torch\lib\nvrtc64_112_0.dll` | `.dll` | 40,629,248 |
| `.venv_rvc\Lib\site-packages\torch\lib\libprotoc.lib` | `.lib` | 39,640,160 |
| `.venv_rvc\Lib\site-packages\torch\lib\libprotobuf.lib` | `.lib` | 37,787,236 |
| `.venv_rvc\Lib\site-packages\numpy\.libs\libopenblas.FB5AE2TYXYH2IJRDKGDGQ3XBKLKTF43H.gfortran-win_amd64.dll` | `.dll` | 35,695,412 |
| `.venv_rvc\Lib\site-packages\parselmouth.cp310-win_amd64.pyd` | `.pyd` | 33,037,824 |
| `.venv_rvc\Lib\site-packages\torch\lib\torch_cpu.lib` | `.lib` | 28,602,118 |
| `voice_models\voices-v1.0.bin` | `.bin` | 28,214,398 |
| `.venv_rvc\Lib\site-packages\faiss_cpu.libs\openblas-34e6e391ae70f97921193cc485380a5a.dll` | `.dll` | 28,184,576 |
| `voice_models\speaker\wespeaker_en_voxceleb_resnet34.onnx` | `.onnx` | 26,534,365 |
| `.venv\Scripts\ruff.exe` | `.exe` | 26,332,672 |
| `.venv_rvc\Lib\site-packages\torch\lib\kineto.lib` | `.lib` | 21,289,950 |
| `.venv\Lib\site-packages\PySide6\opengl32sw.dll` | `.dll` | 20,639,544 |
| `.venv_voice\Lib\site-packages\numpy.libs\libscipy_openblas64_-ed4f167a5330424524f45258e7ca2c8d.dll` | `.dll` | 20,589,056 |
| `.venv_kokoro\Lib\site-packages\numpy.libs\libscipy_openblas64_-13e2df515630b4a41f92893938845698.dll` | `.dll` | 20,390,912 |
| `.venv_rvc\Lib\site-packages\scipy.libs\libscipy_openblas-f07f5a5d207a3a47104dca54d6d0c86a.dll` | `.dll` | 20,155,392 |
| `.venv_voice\Lib\site-packages\onnxruntime\capi\onnxruntime_pybind11_state.pyd` | `.pyd` | 19,998,048 |
| `.venv_voice\Lib\site-packages\av.libs\avcodec-63-2756d4fffb772585dcdece87427716a4.dll` | `.dll` | 19,569,664 |
| `.venv_kokoro\Lib\site-packages\onnxruntime\capi\onnxruntime_pybind11_state.pyd` | `.pyd` | 19,301,960 |
| `.venv_voice\Lib\site-packages\onnxruntime\capi\onnxruntime.dll` | `.dll` | 19,288,928 |
| `.venv_rvc\Lib\site-packages\av.libs\avcodec-62-0f4d449c1bbaaa5eeb9f8a10b4cc7e85.dll` | `.dll` | 19,213,824 |
| `.venv_voice\Lib\site-packages\sherpa_onnx\lib\onnxruntime.dll` | `.dll` | 17,799,168 |
| `.venv_voice\Scripts\onnxruntime.dll` | `.dll` | 17,799,168 |
| `voice_models\teto.index` | `.index` | 16,490,459 |
| `.venv_kokoro\Lib\site-packages\onnxruntime\capi\onnxruntime.dll` | `.dll` | 15,709,728 |
| `.venv_rvc\Lib\site-packages\torch\lib\torch_python.dll` | `.dll` | 14,642,176 |
| `.venv\Lib\site-packages\PySide6\avcodec-63.dll` | `.dll` | 14,123,832 |
| `.venv_voice\Lib\site-packages\av.libs\libx265-ee9d492f3fb55d0a3b564bb1bf4f6822.dll` | `.dll` | 12,830,720 |
| `.venv_rvc\Lib\site-packages\av.libs\libx265-7e74dd5103fd9dad5114dffeefd474ce.dll` | `.dll` | 12,564,480 |
| `.venv\Lib\site-packages\PySide6\Qt6Core.dll` | `.dll` | 10,472,760 |
| `.venv\Lib\site-packages\PySide6\Qt6Gui.dll` | `.dll` | 9,683,256 |
| `.venv_voice\Lib\site-packages\hf_xet\hf_xet.pyd` | `.pyd` | 9,357,824 |
| `.venv\Lib\site-packages\PySide6\QtOpenGL.pyd` | `.pyd` | 8,685,880 |
| `.venv_rvc\Lib\site-packages\torch\lib\nvrtc-builtins64_118.dll` | `.dll` | 7,909,888 |
| `.venv\Lib\site-packages\PIL\_avif.cp314-win_amd64.pyd` | `.pyd` | 7,890,432 |
| `.venv_voice\Lib\site-packages\tokenizers\tokenizers.pyd` | `.pyd` | 7,860,736 |
| `.venv_voice\Lib\site-packages\av.libs\libSvtAv1Enc-7a2b2046575991edd70ef501ca085458.dll` | `.dll` | 7,724,032 |
| `.venv_rvc\Lib\site-packages\av.libs\libSvtAv1Enc-5eeef79489c86980df49968253b5be77.dll` | `.dll` | 7,604,736 |
| `.venv_rvc\Lib\site-packages\faiss\_swigfaiss.cp310-win_amd64.pyd` | `.pyd` | 7,329,792 |
| `.venv\Lib\site-packages\PySide6\Qt6Quick.dll` | `.dll` | 6,752,568 |
| `.venv\Lib\site-packages\PySide6\Qt6Widgets.dll` | `.dll` | 6,520,120 |
| `.venv_voice\Lib\site-packages\av.libs\avfilter-12-87c7677b784d3ea4ecceb3e6cae9c9f1.dll` | `.dll` | 5,956,608 |
| `.venv_rvc\Lib\site-packages\scipy\optimize\_highspy\_core.cp310-win_amd64.pyd` | `.pyd` | 5,777,920 |
| `.venv_rvc\Lib\site-packages\av.libs\avfilter-11-780a5681e7b21881ef585cd5ce000321.dll` | `.dll` | 5,758,976 |
| `.venv_rvc\Lib\site-packages\torch\bin\nvfuser_tests.exe` | `.exe` | 5,661,184 |
| `.venv_rvc\Lib\site-packages\pydantic_core\_pydantic_core.cp310-win_amd64.pyd` | `.pyd` | 5,555,712 |
| `.venv_voice\Lib\site-packages\sherpa_onnx\lib\_sherpa_onnx.cp312-win_amd64.pyd` | `.pyd` | 5,417,984 |
| `.venv\Lib\site-packages\PySide6\Qt6Qml.dll` | `.dll` | 5,390,136 |
| `.venv\Lib\site-packages\PySide6\Qt6Designer.dll` | `.dll` | 5,259,064 |
| `.venv_rvc\Lib\site-packages\torch\lib\libprotobuf-lite.lib` | `.lib` | 5,167,336 |
| `.venv\Lib\site-packages\PySide6\QtWidgets.pyd` | `.pyd` | 4,911,416 |
| `.venv_rvc\Lib\site-packages\torch\bin\fbgemm.dll` | `.dll` | 4,908,544 |
| `.venv_rvc\Lib\site-packages\torch\lib\fbgemm.dll` | `.dll` | 4,908,544 |
| `.venv\Lib\site-packages\PySide6\Qt6Pdf.dll` | `.dll` | 4,623,672 |
| `.venv\Lib\site-packages\PySide6\Qt6ShaderTools.dll` | `.dll` | 4,480,312 |
| `.venv\Lib\site-packages\PySide6\Qt6Quick3DRuntimeRender.dll` | `.dll` | 4,479,800 |
| `.venv_rvc\Lib\site-packages\torch\lib\nvfuser_codegen.dll` | `.dll` | 4,346,880 |
| `.venv_rvc\Lib\site-packages\torch\lib\cupti64_2022.3.0.dll` | `.dll` | 4,291,584 |
| `.venv_rvc\Lib\site-packages\scipy\sparse\_sparsetools.cp310-win_amd64.pyd` | `.pyd` | 4,275,712 |
| `.venv_voice\Lib\site-packages\sherpa_onnx\lib\sherpa-onnx-c-api.dll` | `.dll` | 4,249,088 |
| `.venv_voice\Scripts\sherpa-onnx-c-api.dll` | `.dll` | 4,249,088 |
| `.venv_kokoro\Lib\site-packages\numpy\_core\_multiarray_umath.cp310-win_amd64.pyd` | `.pyd` | 4,170,752 |
| `.venv\Lib\site-packages\PySide6\qmlls.exe` | `.exe` | 4,164,408 |
| `.venv_rvc\Lib\site-packages\torchaudio\lib\libctc_prefix_decoder.pyd` | `.pyd` | 4,089,344 |
| `.venv_rvc\Lib\site-packages\lxml\etree.cp310-win_amd64.pyd` | `.pyd` | 4,037,120 |
| `.venv\Lib\site-packages\PySide6\QtGui.pyd` | `.pyd` | 3,936,056 |
| `.venv\Lib\site-packages\PySide6\Qt6Quick3DPhysics.dll` | `.dll` | 3,861,816 |
| `.venv_voice\Lib\site-packages\numpy\_core\_multiarray_umath.cp312-win_amd64.pyd` | `.pyd` | 3,855,872 |
| `.venv\Lib\site-packages\PySide6\Qt6QuickControls2FluentWinUI3.dll` | `.dll` | 3,588,920 |
| `.venv\Lib\site-packages\PySide6\QtCore.pyd` | `.pyd` | 3,521,336 |
| `.venv\Lib\site-packages\PySide6\Qt6QuickControls2Imagine.dll` | `.dll` | 3,520,312 |
| `.venv\Lib\site-packages\PySide6\Qt6QuickDialogs2QuickImpl.dll` | `.dll` | 3,370,296 |
| `.venv_rvc\Lib\site-packages\scipy\special\cython_special.cp310-win_amd64.pyd` | `.pyd` | 3,258,368 |
| `.venv\Lib\site-packages\PySide6\Qt6LabsStyleKit.dll` | `.dll` | 2,906,936 |
| `.venv_voice\Lib\site-packages\av.libs\avformat-63-e8c4f8fc30664f2b7e85dcc683bd4b0d.dll` | `.dll` | 2,888,704 |
| `.venv\Lib\site-packages\PySide6\avformat-63.dll` | `.dll` | 2,856,248 |
| `.venv_rvc\Lib\site-packages\av.libs\avformat-62-9c2d3ee2527a13ca0fdcb82b33ed040a.dll` | `.dll` | 2,824,192 |
| `.venv_rvc\Lib\site-packages\torch\bin\protoc.exe` | `.exe` | 2,807,296 |
| `.venv_rvc\Lib\site-packages\scipy\io\_fast_matrix_market\_fmm_core.cp310-win_amd64.pyd` | `.pyd` | 2,755,072 |
| `.venv_rvc\Lib\site-packages\numpy\core\_multiarray_umath.cp310-win_amd64.pyd` | `.pyd` | 2,688,512 |
| `.venv_voice\Lib\site-packages\av.libs\libstdc++-6-7ad22040206bf70776b13a24ec3f87b2.dll` | `.dll` | 2,660,352 |
| `.venv\Lib\site-packages\PIL\_imaging.cp314-win_amd64.pyd` | `.pyd` | 2,627,072 |
| `.venv_rvc\Lib\site-packages\av.libs\libvpx-1-c0f634e6ca42adeec806716d1a9e5c3e.dll` | `.dll` | 2,621,952 |
| `.venv\Lib\site-packages\PySide6\Qt6QuickControls2Material.dll` | `.dll` | 2,620,216 |
| `.venv\Lib\site-packages\PySide6\Qt63DRender.dll` | `.dll` | 2,586,936 |
| `.venv_voice\Lib\site-packages\av.libs\libvpx-1-dd81d2b55a771749d485047772201cc1.dll` | `.dll` | 2,583,552 |
| `.venv\Lib\site-packages\PySide6\Qt6Graphs.dll` | `.dll` | 2,578,232 |
| `.venv_rvc\Lib\site-packages\torchaudio\lib\libtorchaudio.pyd` | `.pyd` | 2,541,568 |
| `.venv\Lib\site-packages\PySide6\Qt6QuickControls2Basic.dll` | `.dll` | 2,539,832 |
| `.venv_rvc\Lib\site-packages\av.libs\libstdc++-6-6cc2d0c6172bc373353f289ef20782fe.dll` | `.dll` | 2,456,064 |
| `.venv\Lib\site-packages\PySide6\resources\v8_context_snapshot.debug.bin` | `.bin` | 2,450,939 |
| `.venv\Lib\site-packages\PySide6\Qt6DesignerComponents.dll` | `.dll` | 2,444,088 |
| `.venv_rvc\Lib\site-packages\scipy\special\_ufuncs_cxx.cp310-win_amd64.pyd` | `.pyd` | 2,378,240 |
| `.venv\Lib\site-packages\PySide6\Qt6QmlCompiler.dll` | `.dll` | 2,374,456 |
| `.venv_rvc\Lib\site-packages\_soundfile_data\libsndfile_x64.dll` | `.dll` | 2,364,416 |
| `.venv\Lib\site-packages\PySide6\assistant.exe` | `.exe` | 2,359,608 |
| `.venv\Lib\site-packages\PySide6\qmlformat.exe` | `.exe` | 2,351,416 |
| `.venv_rvc\Lib\site-packages\torch\lib\XNNPACK.lib` | `.lib` | 2,310,672 |
| `.venv_rvc\Lib\site-packages\av.libs\libx264-165-71900781b680e0e06a1b966b46fee000.dll` | `.dll` | 2,271,744 |
| `.venv_voice\Lib\site-packages\av.libs\libx264-165-0f71f37cf3f3ee0e2ecac2b06829e9ff.dll` | `.dll` | 2,267,648 |
| `.venv_kokoro\Lib\site-packages\numpy\_core\_simd.cp310-win_amd64.pyd` | `.pyd` | 2,238,464 |
| `.venv\Lib\site-packages\PySide6\Qt6QuickControls2Universal.dll` | `.dll` | 2,213,688 |
| `.venv_voice\Lib\site-packages\av.libs\libdav1d-5469d6ef7baf7426269a9483c24587b7.dll` | `.dll` | 2,203,136 |
| `.venv_rvc\Lib\site-packages\scipy\special\_special_ufuncs.cp310-win_amd64.pyd` | `.pyd` | 2,190,848 |
| `.venv_rvc\Lib\site-packages\av.libs\swscale-9-23c45a0fb3712fe0e8e3dafd8d2fd7d1.dll` | `.dll` | 2,173,952 |
| `.venv\Lib\site-packages\PIL\_imagingft.cp314-win_amd64.pyd` | `.pyd` | 2,171,392 |
| `.venv\Lib\site-packages\PySide6\Qt6QuickControls2Fusion.dll` | `.dll` | 2,127,160 |
| `.venv_voice\Lib\site-packages\av.libs\swscale-10-9af0a10ad7003982e48548ff39e98465.dll` | `.dll` | 2,124,800 |
| `.venv_rvc\Lib\site-packages\av.libs\libdav1d-d92ea30c3d9c9934f860c34d1ba70766.dll` | `.dll` | 2,118,656 |
| `.venv\Lib\site-packages\PySide6\plugins\assetimporters\assimp.dll` | `.dll` | 2,094,904 |
| `.venv_rvc\Lib\site-packages\torch\lib\libiomp5md.dll` | `.dll` | 2,062,976 |
| `.venv\Lib\site-packages\PySide6\Qt6Quick3DParticles.dll` | `.dll` | 2,057,528 |
| `.venv_rvc\Lib\site-packages\scipy\linalg\_flapack.cp310-win_amd64.pyd` | `.pyd` | 2,049,536 |
| `.venv\Lib\site-packages\PySide6\Qt6QuickTemplates2.dll` | `.dll` | 2,048,824 |
| `.venv\Lib\site-packages\PySide6\Qt6OpenGL.dll` | `.dll` | 1,989,944 |
| `.venv\Lib\site-packages\PySide6\plugins\sqldrivers\qsqlite.dll` | `.dll` | 1,987,896 |
| `.venv_rvc\Lib\site-packages\torchcrepe\assets\tiny.pth` | `.pth` | 1,962,363 |
| `.venv\Lib\site-packages\PySide6\plugins\sceneparsers\assimpsceneimport.dll` | `.dll` | 1,890,104 |
| `.venv_rvc\Lib\site-packages\sklearn\_loss\_loss.cp310-win_amd64.pyd` | `.pyd` | 1,790,464 |
| `.venv\Lib\site-packages\PySide6\Qt6Network.dll` | `.dll` | 1,780,536 |
| `.venv_rvc\Lib\site-packages\lxml\objectify.cp310-win_amd64.pyd` | `.pyd` | 1,743,872 |
| `.venv\Lib\site-packages\PySide6\Qt6Charts.dll` | `.dll` | 1,725,752 |
| `.venv_rvc\Lib\site-packages\torchaudio\lib\_torchaudio_ffmpeg4.pyd` | `.pyd` | 1,711,104 |
| `.venv_rvc\Lib\site-packages\torchaudio\lib\_torchaudio_ffmpeg5.pyd` | `.pyd` | 1,711,104 |
| `.venv_rvc\Lib\site-packages\torchaudio\lib\_torchaudio_ffmpeg6.pyd` | `.pyd` | 1,711,104 |
| `.venv_rvc\Lib\site-packages\scipy\spatial\_ckdtree.cp310-win_amd64.pyd` | `.pyd` | 1,700,352 |
| `.venv\Lib\site-packages\PySide6\Qt6Location.dll` | `.dll` | 1,700,152 |
| `.venv_rvc\Lib\site-packages\torch\lib\fmt.lib` | `.lib` | 1,681,842 |
| `.venv_rvc\Lib\site-packages\faiss_cpu.libs\flang-6eb4555b6a5a30f68c242ed302be298b.dll` | `.dll` | 1,680,384 |
| `.venv_rvc\Lib\site-packages\torch\lib\nvfuser_codegen.lib` | `.lib` | 1,660,294 |
| `.venv_voice\Lib\site-packages\av.libs\libvmaf-e1698aa5c58a07400697833b5f19b0a3.dll` | `.dll` | 1,639,936 |
| `.venv_voice\Lib\site-packages\ctranslate2\libiomp5md.dll` | `.dll` | 1,614,192 |
| `.venv\Lib\site-packages\PySide6\qml\QtQuick\VirtualKeyboard\Plugins\OpenWNN\qtvkbopenwnnplugin.dll` | `.dll` | 1,569,080 |
| `.venv_rvc\Lib\site-packages\scipy\special\_gufuncs.cp310-win_amd64.pyd` | `.pyd` | 1,515,008 |
| `.venv\Lib\site-packages\pythonwin\scintilla.dll` | `.dll` | 1,501,696 |
| `.venv_rvc\Lib\site-packages\torch\lib\torch_cuda.lib` | `.lib` | 1,497,902 |
| `.venv\Lib\site-packages\PySide6\Qt6Quick3D.dll` | `.dll` | 1,490,744 |
| `.venv_rvc\Lib\site-packages\scipy\stats\_unuran\unuran_wrapper.cp310-win_amd64.pyd` | `.pyd` | 1,480,704 |
| `.venv_rvc\Lib\site-packages\scipy\special\_ufuncs.cp310-win_amd64.pyd` | `.pyd` | 1,471,488 |
| `.venv_rvc\Lib\site-packages\torch\lib\fbgemm.lib` | `.lib` | 1,430,618 |
| `.venv\Lib\site-packages\PySide6\Qt6Multimedia.dll` | `.dll` | 1,399,096 |
| `.venv_rvc\Lib\site-packages\scipy\spatial\_distance_pybind.cp310-win_amd64.pyd` | `.pyd` | 1,371,136 |
| `.venv\Lib\site-packages\PySide6\linguist.exe` | `.exe` | 1,304,376 |
| `.venv_rvc\Lib\site-packages\nvfuser\_C.cp310-win_amd64.pyd` | `.pyd` | 1,284,608 |
| `.venv\Lib\site-packages\PySide6\swscale-10.dll` | `.dll` | 1,265,976 |
| `.venv_voice\Lib\site-packages\faster_whisper\assets\silero_vad_v6.onnx` | `.onnx` | 1,245,151 |
| `.venv_rvc\Lib\site-packages\torchaudio\lib\libtorchaudio_ffmpeg4.pyd` | `.pyd` | 1,225,216 |
| `.venv_rvc\Lib\site-packages\torchaudio\lib\libtorchaudio_ffmpeg5.pyd` | `.pyd` | 1,225,216 |
| `.venv_rvc\Lib\site-packages\torchaudio\lib\libtorchaudio_ffmpeg6.pyd` | `.pyd` | 1,225,216 |
| `.venv_rvc\Lib\site-packages\scipy\optimize\_highspy\_highs_options.cp310-win_amd64.pyd` | `.pyd` | 1,218,048 |
| `.venv_rvc\Lib\site-packages\numpy\core\_simd.cp310-win_amd64.pyd` | `.pyd` | 1,201,664 |
| `.venv\Lib\site-packages\PySide6\Qt6DataVisualization.dll` | `.dll` | 1,201,464 |
| `.venv\Lib\site-packages\PySide6\Qt6QuickNativeStyle.dll` | `.dll` | 1,200,440 |
| `.venv\Lib\site-packages\PySide6\qml\QtQuick\VirtualKeyboard\Plugins\Pinyin\qtvkbpinyinplugin.dll` | `.dll` | 1,191,736 |
| `.venv_rvc\Lib\site-packages\scipy\interpolate\_bspl.cp310-win_amd64.pyd` | `.pyd` | 1,174,528 |
| `.venv\Lib\site-packages\PySide6\avutil-61.dll` | `.dll` | 1,166,136 |
| `.venv_rvc\Lib\site-packages\scipy\interpolate\_rbfinterp_pythran.cp310-win_amd64.pyd` | `.pyd` | 1,162,752 |
| `.venv_voice\Lib\site-packages\av.libs\avutil-61-e540ec7976bbd26a4a94dc737be3001c.dll` | `.dll` | 1,157,632 |
| `.venv_rvc\Lib\site-packages\av.libs\avutil-60-21bd72d722406bd9f4b24262cf4b35f3.dll` | `.dll` | 1,144,832 |
| `.venv_rvc\Lib\site-packages\av.libs\libiconv-2-52797ea4538a440d60943a017fb87a4f.dll` | `.dll` | 1,141,248 |
| `.venv_voice\Lib\site-packages\av.libs\libiconv-2-5e7e51fe6a6e182df6c9f30f41700345.dll` | `.dll` | 1,141,248 |
| `.venv\Lib\site-packages\PySide6\Qt3DRender.pyd` | `.pyd` | 1,141,048 |
| `logs\listen3\3_very_emotional_teto.wav` | `.wav` | 1,131,244 |
| `logs\listen3\3_very_emotional_teto_no_breath.wav` | `.wav` | 1,131,244 |
| `logs\listen6\very_emotional_A_old_way.wav` | `.wav` | 1,131,244 |
| `logs\listen6\very_emotional_B_ceiling420.wav` | `.wav` | 1,131,244 |
| `logs\listen6\very_emotional_C_ceiling380.wav` | `.wav` | 1,131,244 |
| `logs\listen6\very_emotional_D_ceiling420_dim_squeaks.wav` | `.wav` | 1,131,244 |
| `logs\listen7\very_emotional_C_as_before.wav` | `.wav` | 1,131,244 |
| `logs\listen7\very_emotional_E_more_teto_colour.wav` | `.wav` | 1,131,244 |
| `logs\listen7\very_emotional_F_her_own_loudness.wav` | `.wav` | 1,131,244 |
| `logs\listen7\very_emotional_G_protect_breaths.wav` | `.wav` | 1,131,244 |
| `logs\listen7\very_emotional_H_colour_and_loudness.wav` | `.wav` | 1,131,244 |
| `logs\listen3\0_NOW_emma_kokoro_teto.wav` | `.wav` | 1,129,644 |
| `logs\listen4\grid\emma_p6_prot33_idx5_run0.wav` | `.wav` | 1,129,644 |
| `logs\listen4\grid\emma_p6_prot33_idx5_run1.wav` | `.wav` | 1,129,644 |
| `logs\listen4\grid\emma_p6_prot33_idx5_run2.wav` | `.wav` | 1,129,644 |
| `logs\listen4\grid\emma_p6_prot33_idx5_run3.wav` | `.wav` | 1,129,644 |
| `logs\listen4\grid\emma_p6_prot50_idx5_run0.wav` | `.wav` | 1,129,644 |
| `logs\listen4\grid\emma_p6_prot50_idx5_run1.wav` | `.wav` | 1,129,644 |
| `logs\listen4\grid\emma_p6_prot50_idx5_run2.wav` | `.wav` | 1,129,644 |
| `logs\listen4\grid\emma_p6_prot50_idx5_run3.wav` | `.wav` | 1,129,644 |
| `logs\listen5\2_emma_teto_FIXED.wav` | `.wav` | 1,129,644 |
| `logs\listen5\2_emma_teto_old_way.wav` | `.wav` | 1,129,644 |
| `logs\listen3\2_lively_teto.wav` | `.wav` | 1,128,044 |
| `logs\listen3\2_lively_teto_no_breath.wav` | `.wav` | 1,128,044 |
| `logs\listen4\A_same_as_before.wav` | `.wav` | 1,128,044 |
| `logs\listen4\B_protect033.wav` | `.wav` | 1,128,044 |
| `logs\listen4\C_protect020.wav` | `.wav` | 1,128,044 |
| `logs\listen4\D_pitch4_protect033.wav` | `.wav` | 1,128,044 |
| `logs\listen4\E_ceiling_protect033.wav` | `.wav` | 1,128,044 |
| `logs\listen4\F_ceiling_smooth_protect033.wav` | `.wav` | 1,128,044 |
| `logs\listen4\G_ceiling_smooth_index03.wav` | `.wav` | 1,128,044 |
| `logs\listen4\H_pitch4_ceiling_smooth.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p3_prot33_idx3_run0.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p3_prot33_idx3_run1.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p3_prot33_idx3_run2.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p3_prot33_idx3_run3.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p3_prot33_idx5_run0.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p3_prot33_idx5_run1.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p3_prot33_idx5_run2.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p3_prot33_idx5_run3.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p3_prot50_idx3_run0.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p3_prot50_idx3_run1.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p3_prot50_idx3_run2.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p3_prot50_idx3_run3.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p3_prot50_idx5_run0.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p3_prot50_idx5_run1.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p3_prot50_idx5_run2.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p3_prot50_idx5_run3.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p4_prot33_idx3_run0.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p4_prot33_idx3_run1.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p4_prot33_idx3_run2.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p4_prot33_idx3_run3.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p4_prot33_idx5_run0.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p4_prot33_idx5_run1.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p4_prot33_idx5_run2.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p4_prot33_idx5_run3.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p4_prot50_idx3_run0.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p4_prot50_idx3_run1.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p4_prot50_idx3_run2.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p4_prot50_idx3_run3.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p4_prot50_idx5_run0.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p4_prot50_idx5_run1.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p4_prot50_idx5_run2.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p4_prot50_idx5_run3.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p6_prot33_idx3_run0.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p6_prot33_idx3_run1.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p6_prot33_idx3_run2.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p6_prot33_idx3_run3.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p6_prot33_idx5_run0.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p6_prot33_idx5_run1.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p6_prot33_idx5_run2.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p6_prot33_idx5_run3.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p6_prot50_idx3_run0.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p6_prot50_idx3_run1.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p6_prot50_idx3_run2.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p6_prot50_idx3_run3.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p6_prot50_idx5_run0.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p6_prot50_idx5_run1.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p6_prot50_idx5_run2.wav` | `.wav` | 1,128,044 |
| `logs\listen4\grid\lively_p6_prot50_idx5_run3.wav` | `.wav` | 1,128,044 |
| `logs\listen6\lively_A_old_way.wav` | `.wav` | 1,128,044 |
| `logs\listen6\lively_B_ceiling420.wav` | `.wav` | 1,128,044 |
| `logs\listen6\lively_C_ceiling380.wav` | `.wav` | 1,128,044 |
| `logs\listen6\lively_D_ceiling420_dim_squeaks.wav` | `.wav` | 1,128,044 |
| `.venv_rvc\Lib\site-packages\scipy\spatial\_qhull.cp310-win_amd64.pyd` | `.pyd` | 1,097,728 |
| `.venv_rvc\Lib\site-packages\scipy\stats\_stats_pythran.cp310-win_amd64.pyd` | `.pyd` | 1,085,952 |
| `.venv\Lib\site-packages\PySide6\plugins\platforms\qdirect2d.dll` | `.dll` | 1,082,168 |
| `.venv_rvc\Lib\site-packages\scipy\fft\_pocketfft\pypocketfft.cp310-win_amd64.pyd` | `.pyd` | 1,074,688 |
| `.venv_rvc\Lib\site-packages\scipy\linalg\_linalg_pythran.cp310-win_amd64.pyd` | `.pyd` | 1,061,376 |

## Storage classification

Context-aware, mutually exclusive classification. `voice_models` is classified as voice models; model checkpoint/inference extensions are classified as AI models even when found inside an environment; virtual-environment remainder is dependency/runtime; logs/snapshots and bytecode are generated/cache; project code outside those areas is source. Classification is heuristic for miscellaneous assets.

| Category | Bytes | % total |
|---|---:|---:|
| Python dependencies and native binaries | 7,227,806,398 | 79.587% |
| Voice models | 859,635,656 | 9.466% |
| Other AI models | 827,726,765 | 9.114% |
| Caches and generated files | 147,060,214 | 1.619% |
| Other assets | 16,712,683 | 0.184% |
| Python source code | 2,352,324 | 0.026% |
| Documentation | 208,715 | 0.002% |
| Data and configuration | 126,855 | 0.001% |
| Other source code | 3,905 | 0.000% |

### Interpretation

- Four virtual environments (`.venv`, `.venv_kokoro`, `.venv_rvc`, `.venv_voice`) occupy **8,055,533,163 bytes** by subtree; this includes both dependency/runtime files and the model files separately classified above.
- `voice_models/` occupies **859,635,656 bytes** (0.860 GB decimal).
- The largest direct storage category is Python dependencies/native binaries because large Torch, CUDA, Qt and related runtime files reside under the virtual environments.

## Duplicate and generated-file checks

- SHA-256 checked **43,240** files with non-unique logical sizes (all possible exact duplicates must have equal size); **0 hash read errors**. This includes all files in duplicate-size buckets, not just sampled files.
- Exact duplicate groups: **3,665**; occurrences in those groups: **9,285**; redundant extra copies (one copy per group retained): **90,427,547 bytes** (90.428 MB decimal).
- Examples include root project Python files mirrored in `logs\_deploy\` and repeated package files across separate virtual environments. Same-size matching was followed by SHA-256 equality.
- Outside all `.venv*` directories and excluding the generated `logs\_deploy` snapshot, there are **281 `.py` files totaling 3,830,301 bytes**; this is a path-based first-party candidate count, not provenance proof. Python files under `.venv*` are installed third-party dependency source; copies under `logs\_deploy\` are deployment snapshots. `.pyc` files (17,105, 232,840,120 bytes) are generated bytecode, not source. Remaining Python files include application/test/utility code; no git provenance analysis was performed to assert every file’s authorship.
- Virtual environments present: `.venv`, `.venv_kokoro`, `.venv_rvc`, `.venv_voice`.
- Caches/generated locations present: `.ruff_cache`, `__pycache__`, `.pyc` bytecode, `logs` (including deployment snapshot and generated listen/grid data), `snapshots`; these contribute to the measured totals. The whole `logs` subtree measured **130,880,427 bytes**.

## Limitations and reconciliation

- Walk found 54,279 files and 5,596 directory entries; Explorer listed 54,278 files and 5,593 folders, a difference of +1 file and +3 directories. All files reached by the walk were stat-able; walk errors: **0**.
- Measured logical total differs from Explorer’s byte count by only 41 bytes. Explorer’s “size on disk” is a separate allocation metric and was not measured by this Python walk.
- AST declaration counts are syntactic and include dependency/test code; nested functions are counted as function definitions, methods are separately counted among direct class members. Package count is the count of `__init__.py` files, not import-discovery semantics.
- “Physical lines” here means text lines separated by recognized newline sequences; a final unterminated non-empty line counts as one line. Decoding used UTF-8 with replacement for malformed bytes.
- No access errors were observed during the filesystem walk, AST scan, or duplicate candidate hashing. Hashing did not reread unique-size files, since distinct sizes cannot be exact duplicates.
