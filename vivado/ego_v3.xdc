## EGO-XZ7 v3 pins (same as HW3: Waveshare 3.5" LCD on JA2, BTNC, LED0/1)
## SPI LCD on JA2
set_property PACKAGE_PIN AB6  [get_ports lcd_sck]
set_property PACKAGE_PIN Y11  [get_ports lcd_mosi]
set_property PACKAGE_PIN Y10  [get_ports lcd_miso]
set_property PACKAGE_PIN AB4  [get_ports lcd_cs]
set_property PACKAGE_PIN AB7  [get_ports tp_cs]
set_property PACKAGE_PIN AB1  [get_ports {LCD_GPIO_tri_io[0]}]
set_property PACKAGE_PIN AB5  [get_ports {LCD_GPIO_tri_io[1]}]
set_property PACKAGE_PIN AB10 [get_ports {LCD_GPIO_tri_io[2]}]
set_property PULLUP true      [get_ports {LCD_GPIO_tri_io[2]}]
set_property IOSTANDARD LVCMOS33 [get_ports {lcd_sck lcd_mosi lcd_miso lcd_cs tp_cs}]
set_property IOSTANDARD LVCMOS33 [get_ports {LCD_GPIO_tri_io[*]}]
## assignment 3: BTNC, LED0, LED1
set_property PACKAGE_PIN P16 [get_ports btn_in_0]
set_property PACKAGE_PIN T22 [get_ports {led_out_0[0]}]
set_property PACKAGE_PIN T21 [get_ports {led_out_0[1]}]
set_property IOSTANDARD LVCMOS33 [get_ports btn_in_0]
set_property IOSTANDARD LVCMOS33 [get_ports {led_out_0[*]}]