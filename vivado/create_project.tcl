# =============================================================================
# create_project.tcl  -  EGO-XZ7 hardware from scratch (Vivado 2026.1)
#
#   Vivado Tcl Console (no project open):
#       cd <this repo>/vivado
#       source create_project.tcl
#   or from a shell:
#       vivado -mode batch -source create_project.tcl
#
# Makes vivado/ego_xz7/ego_xz7.xpr (stops if that folder already exists), adds
# rtl/*.v and ego_v3.xdc, re-creates the block design from design_1_bd.tcl,
# builds the bitstream and writes, in vivado/ego_xz7/out/:
#   design_1_wrapper.bit  design_1_wrapper.xsa  timing.rpt  utilization.rpt  power.rpt
# =============================================================================
set here [file dirname [file normalize [info script]]]
set root [file dirname $here]
set name ego_xz7
set dir  [file join $here $name]
set out  [file join $dir out]
proc say {msg} { puts "*** EGO-XZ7: $msg" }

if {[file exists $dir]} { error "$dir already exists - rename or delete it first" }
create_project $name $dir -part xc7z020clg484-1

# ---- RTL (module references in the block design) and constraints
add_files -norecurse [list \
    [file join $root rtl flower_feat.v] [file join $root rtl mailbox.v] [file join $root rtl led_irq_ctrl.v] \
    [file join $root rtl rv_subsys.v] [file join $root rtl picorv32.v] [file join $root rtl rv_fw_ram.v]]
add_files -fileset constrs_1 -norecurse [file join $here ego_v3.xdc]
update_compile_order -fileset sources_1

# ---- block design: PS7, AXI DMA, SmartConnects, reset, flower_feat, mailbox, rv_subsys, led_irq_ctrl
source [file join $here design_1_bd.tcl]
set bdf [get_files -quiet design_1.bd]
if {$bdf eq ""} { error "design_1_bd.tcl did not create design_1.bd (see the messages above)" }
source [file join $here check_v3.tcl]           ;# 62 checks: IPs, connections, interrupts, addresses
if {$::bad != 0} { error "check_v3.tcl: $::bad FAIL" }
validate_bd_design
save_bd_design
generate_target all $bdf
set wrapper [make_wrapper -files $bdf -top]
add_files -norecurse $wrapper
set_property top design_1_wrapper [current_fileset]
update_compile_order -fileset sources_1
say "project ready: [file join $dir $name.xpr]"

# ---- bitstream
launch_runs impl_1 -to_step write_bitstream -jobs 2
wait_on_run impl_1
if {[get_property PROGRESS [get_runs impl_1]] ne "100%"} {
    error "impl_1 did not finish: [get_property STATUS [get_runs impl_1]]"
}
file mkdir $out
open_run impl_1
set wns [get_property SLACK [get_timing_paths -max_paths 1 -nworst 1 -setup]]
set whs [get_property SLACK [get_timing_paths -max_paths 1 -nworst 1 -hold]]
report_timing_summary -file [file join $out timing.rpt]
report_utilization    -file [file join $out utilization.rpt]
report_power          -file [file join $out power.rpt]
file copy -force [file join [get_property DIRECTORY [get_runs impl_1]] design_1_wrapper.bit] [file join $out design_1_wrapper.bit]
write_hw_platform -fixed -include_bit -force [file join $out design_1_wrapper.xsa]
say "WNS $wns ns, WHS $whs ns"
if {$wns < 0 || $whs < 0} { say "WARNING: timing NOT met" }
say "DONE -> $out"
