# make        -> rv_fw_ram.v for the board (50 MHz timing)
# make sim    -> sim/rv_fw_ram.v with fast timing for the testbench
CROSS  ?= riscv64-unknown-elf-
CFLAGS  = -march=rv32i -mabi=ilp32 -Os -ffreestanding -nostdlib -Wall -Wextra
all: ../rtl/rv_fw_ram.v
sim: sim/rv_fw_ram.v
../rtl/rv_fw_ram.v: firmware.bin
	python3 bin2v.py $< $@
sim/rv_fw_ram.v: sim/firmware.bin
	python3 bin2v.py $< $@
firmware.elf: start.S main.c link.ld
	$(CROSS)gcc $(CFLAGS) -T link.ld -o $@ start.S main.c
sim/firmware.elf: start.S main.c link.ld
	mkdir -p sim
	$(CROSS)gcc $(CFLAGS) -DSIM -T link.ld -o $@ start.S main.c
%.bin: %.elf
	$(CROSS)objcopy -O binary $< $@
	$(CROSS)size $<
clean:
	rm -rf firmware.elf firmware.bin sim
