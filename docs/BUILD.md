# 從原始碼建置與測試

## 建置

| 步驟 | 指令或位置 | 需要的工具 |
|---|---|---|
| 硬體單元測試 | `sh tb/run_tests.sh` | Icarus Verilog、Python 3、riscv64-unknown-elf-gcc |
| RISC-V 韌體 | `make -C riscv`（產生 `rtl/rv_fw_ram.v`） | riscv64-unknown-elf-gcc |
| Vivado 專案、bitstream、XSA | 見 [vivado/README.md](../vivado/README.md) | Vivado 2026.1 |
| FSBL | Vitis：用 XSA 建 platform → Build → `zynq_fsbl/build/fsbl.elf` | Vitis 2026.1 |
| U-Boot | `sh linux/u-boot/build_uboot.sh` | arm-linux-gnueabihf-gcc、git |
| Kernel＋模組 | `sh linux/kernel/build_kernel.sh` | arm-linux-gnueabihf-gcc、git |
| BOOT.BIN、boot.scr、system.dtb | `sh linux/boot/make_boot.sh <fsbl/bit/u-boot 所在資料夾>` | bootgen、mkimage、dtc |
| Ubuntu 安裝程式 | `sh linux/rootfs/installer/make_installer.sh <busybox> <mke2fs>` | 編過的 kernel（`gen_init_cpio`） |
| 驅動 | `make -C driver/flower_feat KDIR=<編過的 kernel> ARCH=arm CROSS_COMPILE=arm-linux-gnueabihf-`（`egombox`、`ledirq` 相同） | arm-linux-gnueabihf-gcc |
| 使用者程式 | `make -C driver/apps CC=arm-linux-gnueabihf-gcc LDFLAGS=-static` | arm-linux-gnueabihf-gcc |

Linux 部分在 Linux 或 WSL 上執行（測過的環境：Ubuntu 24.04，套件 `gcc-arm-linux-gnueabihf` 13.3.0、`gcc-riscv64-unknown-elf` 13.2.0、`iverilog` 12.0）。**驗證**：在這個環境下，用這個 repo 的設定與腳本重新產生的 BOOT.BIN、system.dtb、boot.scr，以及三個驅動 `.ko` 和三個使用者程式，都和 Release 裡的檔案逐位元組相同；安裝程式的內容也相同；`make -C riscv` 產生的 `rtl/rv_fw_ram.v` 和 repo 裡的相同。Vivado 2026.1 用 `vivado/create_project.tcl` 從空專案建出的 bitstream，和 Release 裡 BOOT.BIN 用的那一個，除了檔頭的建立時間（4 個位元組）以外完全相同。

> 上面的比對是用 Release v3.7.30 當時的程式做的。之後 repo 有兩次修改，版本號沒有變：2026-12-26 改了 RISC-V 韌體（拿掉 LED1 閃爍），所以現在重新產生的 bitstream 和 BOOT.BIN 會和 Release 不同；2026-12-29 刪掉沒用到的程式碼，功能和 Release 相同。

## 測試

```
sh tb/run_tests.sh                                   # 硬體：led_irq_ctrl、flower_feat（逐位元）、RISC-V 系統、記憶體存取次數
cd egodesk && EGO_FAKE=1 python3 -m pytest -q tests  # 軟體單元測試
python3 ../tb/check_python.py                        # 電路模擬的特徵和 Python 版逐位元比對
python3 ../tb/mutation_test.py                       # 突變測試：故意植入 12 種錯誤，看測試抓不抓得到
EGO_FAKE=1 python3 tests/attack_web.py               # 網頁攻擊測試
EGO_FAKE=1 python3 tests/attack_mqtt.py              # MQTT 攻擊測試（需要 mosquitto）
EGO_FAKE=1 python3 tests/sim_web.py 400 1            # 隨機模擬 400 步
EGO_FAKE=1 python3 tests/ui_check.py <截圖資料夾>      # 瀏覽器畫面測試（需要 playwright）
EGO_FAKE=1 python3 tests/release_check.py herb_dataset_650.zip model_v3.7.zip   # 照 INSTALL.md 安裝 Release 的照片和模型再辨識
```

每一版的測試結果和抓到的問題，記在 [egodesk/tests/TEST_REPORT.md](../egodesk/tests/TEST_REPORT.md)。

「建置」的指令和第一行測試在 repo 根目錄執行，其餘測試在 `egodesk/` 裡執行。用現成檔案安裝，見 [INSTALL.md](INSTALL.md)。
