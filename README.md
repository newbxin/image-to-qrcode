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
5CD97A3DA43900100253648A14C8B0CA02BDEE76C8E9976726BF7C02B7A6C328
```

## Usage

```powershell
image-to-qrcode encode .\example.zip -o .\example.avi
image-to-qrcode encode .\example.zip -o .\example.mp4 --video-format mp4 --profile mp4-safe
image-to-qrcode decode .\example.avi -o .\restored.zip
image-to-qrcode diagnose .\example.mp4
image-to-qrcode verify .\example.zip .\example.avi
```

The default `local` profile favors faster local-only transfer:

- 1024x1024 frames
- 2 fps
- 512-byte data shards
- 2 repeated frames per shard
- no parity shards

Use `--profile social` for more robust but much larger videos:

- 1080x1080 frames
- 1 fps
- 256-byte data shards
- 4 repeated frames per shard
- 20% parity shards per group

Use `--profile mp4-safe` for MP4 output or lossy playback paths:

- 1080x1080 frames
- 1 fps
- 128-byte data shards
- 6 repeated frames per shard
- 100% parity shards per group
- 16 shards per parity group

`.avi` is still the fastest and most reliable local-transfer format. MP4 uses lossy compression, so `local` is not recommended for reliable MP4 recovery.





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
  - `local`：默认，本地传输，更快，容错较低
  - `social`：高容错，更慢，视频更大
  - `mp4-safe`：MP4/有损压缩推荐配置，更慢、视频更大但更稳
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
- `--video-format TEXT`
  - 输出视频格式，支持 `auto`、`avi`、`mp4`
  - 默认 `auto`，按 `-o` 的文件后缀判断；没有后缀时使用 `.avi`
  - 显式指定 `mp4` 时，输出路径会自动规范成 `.mp4`
  - MP4 输出且未指定 `--profile` 时，会自动使用 `mp4-safe`
- `--verify-output TEXT`
  - 生成后是否立即解码验证，支持 `auto`、`always`、`never`
  - 默认 `auto`：MP4 自动验证，AVI 不自动验证
- `--qr-check TEXT`
  - 二维码渲染自检模式，支持 `none`、`first`、`all`
  - 默认 `first`，只检查 manifest 和第一个数据分片，速度较快
  - `all` 最稳但最慢；`none` 最快但不会提前发现不可读二维码
- `--force`
  - 覆盖已有输出视频
- `--workdir PATH`
  - 保留渲染出来的 PNG 帧，方便调试

执行时会输出进度提示。`encode` 会显示已写入帧数和完成百分比，`decode` 会显示已扫描帧数和已识别 QR payload 数；完成后会打印 `Encode complete` 或 `Decode complete`。

示例：

```powershell
image-to-qrcode encode .\file.zip -o .\file.avi --profile local --force
image-to-qrcode encode .\file.zip -o .\file.avi --profile social --chunk-size 128 --repeat 8
image-to-qrcode encode .\file.zip -o .\file.mp4 --video-format mp4 --profile mp4-safe
image-to-qrcode encode .\file.zip -o .\file.avi --profile local --qr-check none
```

快速encode示例：

```
// 安全
image-to-qrcode encode .\core.zip -o .\core.mp4 --video-format mp4 --profile mp4-safe --force
// 快速
image-to-qrcode encode .\core.zip -o .\core.mp4 --video-format mp4 --profile local --chunk-size 1024 --repeat 1 --qr-check none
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

**diagnose**
```powershell
image-to-qrcode diagnose VIDEO
```

`diagnose` 不会恢复文件，只会统计视频中 QR payload 的识别情况、manifest、每组 data/parity 分片覆盖率，以及视频是否理论上可恢复。



## 当前 `encode` 默认参数是

```text
--profile local
```

也就是说不写参数时默认走 `local` 配置。

`local` 默认值：

```text
--chunk-size 512
--repeat 2
--parity-percent 0
--fps 2.0
--qr-check first
```

另外内部还有几个固定配置：

```text
frame_size: 1024
manifest_repeat: 4
group_size: 32
qr_border: 4
qr_box_size: 8
```

如果显式使用：

```powershell
image-to-qrcode encode .\file.zip -o .\file.avi --profile social
```

`social` 默认值是：

```text
--chunk-size 256
--repeat 4
--parity-percent 20
--fps 1.0
```

内部固定配置：

```text
frame_size: 1080
manifest_repeat: 12
group_size: 32
qr_border: 6
qr_box_size: 8
```

`--force` 默认是关闭，`--workdir` 默认不保存 PNG 帧。
