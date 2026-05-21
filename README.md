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





## 当前 `encode/decode` 参数如下

**encode**
```powershell
image-to-qrcode encode INPUT_PATH -o OUTPUT [OPTIONS]
```

必填：

- `INPUT_PATH`：要编码的文件或目录
- `--output`, `-o`：输出视频路径，建议 `.avi`

可选：

- `--profile TEXT`
  - `social`：默认，高容错，更慢，视频更大
  - `local`：本地传输，更快，容错较低
- `--chunk-size INTEGER`
  - 每个二维码承载的数据字节数
  - 越小越稳，越大越快
- `--repeat INTEGER`
  - 每个分片重复多少帧
  - 越大越抗丢帧，视频越长
- `--parity-percent INTEGER`
  - 冗余纠删比例，范围 `0-100`
  - `social` 默认有冗余，`local` 默认无冗余
- `--fps FLOAT`
  - 视频帧率，最小 `0.1`
- `--force`
  - 覆盖已有输出视频
- `--workdir PATH`
  - 保留渲染出来的 PNG 帧，方便调试

示例：

```powershell
image-to-qrcode encode .\file.zip -o .\file.avi --profile local --force
image-to-qrcode encode .\file.zip -o .\file.avi --profile social --chunk-size 128 --repeat 8
```

**decode**
```powershell
image-to-qrcode decode VIDEO -o OUTPUT [OPTIONS]
```

必填：

- `VIDEO`：要解码的二维码视频
- `--output`, `-o`：恢复输出路径

可选：

- `--force`
  - 覆盖已有文件，或允许写入非空目录
- `--help`
  - 查看帮助

示例：

```powershell
image-to-qrcode decode .\file.avi -o .\restored.zip
image-to-qrcode decode .\file.avi -o .\restored.zip --force
```



## 当前 `encode` 默认参数是

```text
--profile social
```

也就是说不写参数时默认走 `social` 配置。

`social` 默认值：

```text
--chunk-size 256
--repeat 4
--parity-percent 20
--fps 1.0
```

另外内部还有几个固定配置：

```text
frame_size: 1080
manifest_repeat: 12
group_size: 32
qr_border: 6
qr_box_size: 8
```

如果显式使用：

```powershell
image-to-qrcode encode .\file.zip -o .\file.avi --profile local
```

`local` 默认值是：

```text
--chunk-size 512
--repeat 2
--parity-percent 0
--fps 2.0
```

内部固定配置：

```text
frame_size: 1024
manifest_repeat: 4
group_size: 32
qr_border: 4
qr_box_size: 8
```

`--force` 默认是关闭，`--workdir` 默认不保存 PNG 帧。
