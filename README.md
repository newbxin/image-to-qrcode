# image-to-qrcode

Transfer files through QR-code video frames. The first version is a Python CLI that
encodes a file or directory into a QR-code video and decodes it back later.

## Install

```powershell
python -m pip install -e .[dev]
```

## Python 3.12 Offline Wheel

The offline package for Python 3.12 on Windows x64 is:

```text
image-to-qrcode-py312-win_amd64-offline.zip
```

Unzip it on the target machine, then install without internet access:

```powershell
py -3.12 -m pip install --no-index --find-links .\wheelhouse image-to-qrcode
```

If the Python launcher is not available, use the Python 3.12 executable directly:

```powershell
C:\Path\To\Python312\python.exe -m pip install --no-index --find-links .\wheelhouse image-to-qrcode
```

Verify the install:

```powershell
py -3.12 -m image_to_qrcode.cli --help
image-to-qrcode --help
```

Offline package SHA256:

```text
98FA68A11C0FF6AB26FB6AEB6EFF7FE7ABA6739914CAF4481F018F235D5CB022
```

## Usage

```powershell
image-to-qrcode encode .\example.zip -o .\example.avi --profile social
image-to-qrcode decode .\example.avi -o .\restored.zip
image-to-qrcode verify .\example.zip .\example.avi
```

The default `social` profile favors robustness over size:

- 1080x1080 frames
- 1 fps
- 256-byte data shards
- 4 repeated frames per shard
- 20% parity shards per group

Use `--profile local` for faster local-only transfer.
