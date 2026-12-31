# 硬體（Vivado 2026.1）

## 從零建出 bitstream 和 XSA

需要 Vivado 2026.1（免費的 Standard 版就支援 XC7Z020）。

Vivado 開著、沒有開任何專案時，在下方 Tcl Console 輸入（路徑換成你放這個 repo 的位置，用 `/`）：

```
cd C:/path/to/repo/vivado
source create_project.tcl
```

或在命令列：`vivado -mode batch -source create_project.tcl`。

腳本會：

1. 建立 `vivado/ego_xz7/ego_xz7.xpr`（零件 `xc7z020clg484-1`；資料夾已存在就停下，不會覆蓋）。
2. 加入 `rtl/*.v` 和 `ego_v3.xdc`。
3. 用 `design_1_bd.tcl` 重建 Block Design，再用 `check_v3.tcl` 檢查 62 項（IP、連線、中斷、位址），有任何一項失敗就停下。
4. 產生 wrapper、合成、實作、bitstream（約 20～40 分鐘）。
5. 輸出到 `vivado/ego_xz7/out/`：`design_1_wrapper.bit`、`design_1_wrapper.xsa`、`timing.rpt`、`utilization.rpt`、`power.rpt`，最後印出 WNS／WHS。

**驗證（2026-11-27）**：在新資料夾跑這個腳本，62 項檢查全過，WNS +3.640 ns、WHS +0.027 ns，LUT 35,559、FF 11,165、BRAM 3、DSP 0；產生的 bitstream 和 Release 用的那一個只差檔頭的建立時間。2026-12-26 之後 RISC-V 韌體改過，現在重建的 bitstream 會和 Release 不同（只差韌體的 BRAM 內容）。

改了 RISC-V 韌體（`riscv/main.c`）時，先 `make -C riscv` 重新產生 `rtl/rv_fw_ram.v`，再重跑一次。

## Block Design

| 元件 | 說明 | 位址（ARM 看到的） | 中斷 |
|---|---|---|---|
| `processing_system7_0` | Zynq PS：DDR3、UART1、SD0、USB0、ENET0、SPI0（EMIO，螢幕與觸控）、3 個 EMIO GPIO、FCLK0 50 MHz、M_AXI_GP0、S_AXI_HP0、IRQ_F2P | | |
| `led_irq_ctrl_0` | 自己寫：按鈕 BTNC（P16）、LED0（T22）、LED1（T21），去彈跳與中斷 | `0x4000_0000` | IRQ_F2P[0]＝GIC 61 |
| `flower_feat_0` | 自己寫：AXI4-Lite 暫存器＋AXI-Stream 輸入，236 個特徵計數器與投影 | `0x43C0_0000` | IRQ_F2P[1]＝GIC 62 |
| `axi_dma_0` | Xilinx AXI DMA（只用 MM2S，無 SG）：經 HP0 從 DDR 讀，送進 flower_feat | `0x4040_0000` | IRQ_F2P[2]＝GIC 63 |
| `mailbox_0` | 自己寫：ARM 與 RISC-V 互傳 8 個字＋門鈴 | ARM 端 `0x4200_0000`（RISC-V 端 `0x4201_0000`） | IRQ_F2P[3]＝GIC 64 |
| `rv_subsys_0` | 自己寫的外殼：PicoRV32（第三方，ISC）＋8 KB 韌體 RAM＋AXI4-Lite master（PicoRV32 內附的 AXI adapter） | RISC-V 看得到 led_irq_ctrl 與 mailbox 的 RISC-V 端 | |
| SmartConnect ×2、Processor System Reset | Xilinx IP：AXI 互連（ARM 與 RISC-V 兩個 master）、HP0 路徑、重置 | | |

腳位和 I/O 標準在 `ego_v3.xdc`（SPI 螢幕、觸控、按鈕、LED）。

## 檔案

| 檔案 | 用途 |
|---|---|
| `create_project.tcl` | 從零建專案到 bitstream／XSA |
| `design_1_bd.tcl` | Block Design（Vivado `write_bd_tcl` 匯出，含版面配置） |
| `check_v3.tcl` | 檢查 Block Design：IP、連線、中斷、位址（不改任何東西） |
| `ego_v3.xdc` | 腳位與 I/O 標準 |

## 下一步：FSBL 與 BOOT.BIN

1. Vitis 2026.1：用 `design_1_wrapper.xsa` 建 platform（Zynq、standalone、勾 FSBL）→ Build，得到 `zynq_fsbl/build/fsbl.elf`。只改 PL 時 PS 設定（`ps7_init.c`）不變，FSBL 可以沿用。
2. 把 `fsbl.elf`、`design_1_wrapper.bit`、`u-boot.elf`（`linux/u-boot/build_uboot.sh`）放在同一個資料夾，執行 `sh linux/boot/make_boot.sh <那個資料夾>`。
