# =============================================================================
# check_v3.tcl - check a hand-built EGO-XZ7 v3 block design before synthesis
#   Tcl Console (block design open):  source <repo>/vivado/check_v3.tcl   (create_project.tcl runs it)
# Prints PASS / FAIL per item and a total. It changes nothing.
# =============================================================================
set ::ok 0; set ::bad 0
proc chk {cond what} {
    if {[uplevel 1 [list expr $cond]]} { incr ::ok; puts "PASS  $what" } else { incr ::bad; puts "FAIL  $what" }
}
proc cell_of {name} {
    set c [get_bd_cells -quiet -hierarchical -filter "VLNV =~ *:${name}:*"]
    return [lindex $c 0]
}
proc peers {pin} {
    set n [get_bd_nets -quiet -of_objects [get_bd_pins -quiet $pin]]
    if {$n eq ""} { return {} }
    return [concat [get_bd_pins -quiet -of_objects $n] [get_bd_ports -quiet -of_objects $n]]
}
proc on_net {pin pattern} {
    foreach p [peers $pin] { if {[string match $pattern $p]} { return 1 } }
    return 0
}

if {[current_bd_design -quiet] eq ""} { error "open the block design first (Open Block Design)" }
set ps  [cell_of processing_system7]
set ff  [cell_of flower_feat]
set mb  [cell_of mailbox]
set rv  [cell_of rv_subsys]
set lc  [cell_of led_irq_ctrl]
set dma [cell_of axi_dma]
set cc  [cell_of xlconcat]
if {$cc eq ""} { set cc [cell_of ilconcat] }   ;# "Concat (inline)" version
puts "cells: ps=$ps flower=$ff mailbox=$mb rv=$rv led=$lc dma=$dma concat=$cc"
foreach {v n} [list $ps ZYNQ7 $ff flower_feat $mb mailbox $rv rv_subsys $lc led_irq_ctrl $dma "AXI DMA" $cc Concat] {
    chk {$v ne ""} "cell $n exists"
}
if {$::bad} { puts "== stop: add the missing cells first"; return }

# ---------------- PS settings
proc pcw {k} { return [get_property CONFIG.$k [get_bd_cells $::ps]] }
chk {[pcw PCW_USE_M_AXI_GP0] == 1}                      "PS: M_AXI_GP0 on"
chk {[pcw PCW_USE_S_AXI_HP0] == 1}                      "PS: S_AXI_HP0 on"
chk {[pcw PCW_USE_FABRIC_INTERRUPT] == 1 && [pcw PCW_IRQ_F2P_INTR] == 1} "PS: IRQ_F2P on"
chk {abs([pcw PCW_FPGA0_PERIPHERAL_FREQMHZ] - 50) < 0.5} "PS: FCLK0 50 MHz ([pcw PCW_FPGA0_PERIPHERAL_FREQMHZ])"
chk {[pcw PCW_UIPARAM_DDR_PARTNO] eq "MT41K256M16 RE-125"} "PS: DDR MT41K256M16 RE-125"
chk {[pcw PCW_UIPARAM_DDR_BUS_WIDTH] eq "32 Bit"}        "PS: DDR 32 bit"
chk {[pcw PCW_UART1_PERIPHERAL_ENABLE] == 1 && [pcw PCW_UART1_UART1_IO] eq "MIO 48 .. 49"} "PS: UART1 MIO 48-49"
chk {[pcw PCW_SD0_PERIPHERAL_ENABLE] == 1 && [pcw PCW_SD0_SD0_IO] eq "MIO 40 .. 45"} "PS: SD0 MIO 40-45"
chk {[pcw PCW_USB0_PERIPHERAL_ENABLE] == 1 && [pcw PCW_USB0_RESET_IO] eq "MIO 46"} "PS: USB0 + reset MIO 46"
chk {[pcw PCW_ENET0_PERIPHERAL_ENABLE] == 1}             "PS: ENET0 (MQTT network)"
chk {[pcw PCW_SPI0_PERIPHERAL_ENABLE] == 1 && [pcw PCW_SPI0_SPI0_IO] eq "EMIO"} "PS: SPI0 on EMIO"
chk {[pcw PCW_GPIO_EMIO_GPIO_ENABLE] == 1 && [pcw PCW_GPIO_EMIO_GPIO_IO] == 3} "PS: EMIO GPIO width 3"

# ---------------- DMA settings
proc dc {k} { return [get_property CONFIG.$k [get_bd_cells $::dma]] }
chk {[dc c_include_sg] == 0}   "DMA: Scatter Gather off"
chk {[dc c_include_s2mm] == 0} "DMA: write channel (S2MM) off"
chk {[dc c_include_mm2s] == 1} "DMA: read channel (MM2S) on"
chk {[dc c_m_axis_mm2s_tdata_width] == 32} "DMA: stream width 32"
chk {[dc c_sg_length_width] >= 17} "DMA: length register >= 17 bits ([dc c_sg_length_width])"

# ---------------- data paths
set sn [get_bd_intf_nets -quiet -of_objects [get_bd_intf_pins $ff/s_axis]]
chk {$sn ne "" && [lsearch -glob [get_bd_intf_pins -quiet -of_objects $sn] "*$dma/M_AXIS_MM2S"] >= 0} "flower_feat s_axis <- DMA M_AXIS_MM2S"
chk {[get_bd_intf_nets -quiet -of_objects [get_bd_intf_pins $ps/S_AXI_HP0]] ne ""} "PS S_AXI_HP0 connected"
chk {[get_bd_intf_nets -quiet -of_objects [get_bd_intf_pins $rv/m_axi]] ne ""} "RISC-V m_axi connected"

# ---------------- interrupts
set irqn [get_bd_nets -quiet -of_objects [get_bd_pins $ps/IRQ_F2P]]
chk {$irqn ne "" && [on_net $ps/IRQ_F2P "*$cc/dout"]} "IRQ_F2P <- Concat dout"
chk {[on_net $cc/In0 "*$lc/irq"]}           "Concat In0 <- led_irq_ctrl irq   (GIC 61)"
chk {[on_net $cc/In1 "*$ff/irq"]}           "Concat In1 <- flower_feat irq    (GIC 62)"
chk {[on_net $cc/In2 "*$dma/mm2s_introut"]} "Concat In2 <- DMA mm2s_introut   (GIC 63)"
chk {[on_net $cc/In3 "*$mb/irq_a"]}         "Concat In3 <- mailbox irq_a      (GIC 64)"

# ---------------- clocks / resets
set clk [get_bd_nets -of_objects [get_bd_pins $ps/FCLK_CLK0]]
foreach p [list $ps/M_AXI_GP0_ACLK $ps/S_AXI_HP0_ACLK $ff/s_axi_aclk $mb/s_axi_aclk $rv/aclk $lc/s_axi_aclk \
                $dma/s_axi_lite_aclk $dma/m_axi_mm2s_aclk] {
    chk {[get_bd_nets -quiet -of_objects [get_bd_pins $p]] eq $clk} "clock $p <- FCLK_CLK0"
}
foreach p [list $ff/s_axi_aresetn $mb/s_axi_aresetn $rv/aresetn $rv/rv_resetn $lc/s_axi_aresetn $dma/axi_resetn] {
    chk {[on_net $p "*peripheral_aresetn"]} "reset $p <- peripheral_aresetn"
}

# ---------------- external pins (names used by ego_v3.xdc)
foreach p {lcd_sck lcd_mosi lcd_miso lcd_cs tp_cs btn_in_0 led_out_0} {
    chk {[get_bd_ports -quiet $p] ne ""} "port $p"
}
chk {[get_bd_intf_ports -quiet LCD_GPIO] ne ""} "port LCD_GPIO (EMIO GPIO)"
chk {[get_bd_nets -quiet -of_objects [get_bd_pins $ps/SPI0_SS_I]] ne ""} "SPI0_SS_I tied (Constant 1)"

# ---------------- addresses
proc seg_off {space pattern} {
    foreach s [get_bd_addr_segs -quiet -of_objects [get_bd_addr_spaces -quiet $space]] {
        if {[string match $pattern [get_bd_addr_segs -quiet -of_objects $s]]} {
            return [list [get_property OFFSET $s] [get_property RANGE $s]]
        }
    }
    return {}
}
proc addr {space pattern off rng what} {
    set r [seg_off $space $pattern]
    if {$r eq ""} { chk 0 "$what : not assigned in $space"; return }
    set o [lindex $r 0]; set g [lindex $r 1]
    chk {$o == $off && $g == $rng} "$what = [format 0x%08X $o] / [expr {$g/1024}]K (want [format 0x%08X $off] / [expr {$rng/1024}]K)"
}
set A $ps/Data
addr $A "*$lc/s_axi/*"         0x40000000 4096  "ARM   led_irq_ctrl"
addr $A "*$ff/s_axi/*"         0x43C00000 4096  "ARM   flower_feat"
addr $A "*$dma/S_AXI_LITE/*"   0x40400000 65536 "ARM   axi_dma"
addr $A "*$mb/s_axi_a/*"       0x42000000 4096  "ARM   mailbox ARM port"
addr $rv/m_axi "*$lc/s_axi/*"   0x40000000 4096 "RISCV led_irq_ctrl"
addr $rv/m_axi "*$mb/s_axi_r/*" 0x42010000 4096 "RISCV mailbox RISC-V port"
set hp [seg_off $dma/Data_MM2S "*S_AXI_HP0*"]
chk {$hp ne "" && [lindex $hp 0] == 0} "DMA   DDR through HP0 at 0x00000000"

puts "== $::ok PASS, $::bad FAIL"
if {$::bad == 0} { puts "== all good: Validate Design, then Create HDL Wrapper / Generate Bitstream" }
