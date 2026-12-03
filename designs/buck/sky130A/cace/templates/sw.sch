v {xschem version=3.4.5 file_version=1.2
}
G {}
K {}
V {}
S {}
E {}
T {Buck stage for CACE (SIM-2): 5 MHz, D = 0.5 with about 5 ns dead time, 1 uH and 1 uF filter, resistive load; averages over 6 to 12 us. The SETUP block follows the CACE ota-5t example (Apache-2.0) shipped in IIC-OSIC-TOOLS.} -200 -260 0 0 0.3 0.3 {}
C {buck.sym} 0 0 0 0 {name=x1}
C {devices/lab_pin.sym} -50 -10 0 0 {name=l1 sig_type=std_logic lab=Hson}
C {devices/lab_pin.sym} -50 10 0 0 {name=l2 sig_type=std_logic lab=Lson}
C {devices/lab_pin.sym} 50 0 0 1 {name=l3 sig_type=std_logic lab=Sw}
C {devices/lab_pin.sym} 0 -40 0 0 {name=l4 sig_type=std_logic lab=Vin}
C {devices/lab_pin.sym} 0 40 0 0 {name=l5 sig_type=std_logic lab=PGND}
C {devices/vsource.sym} -400 200 0 0 {name=VIN value=CACE\{vdd\} savecurrent=false}
C {devices/lab_pin.sym} -400 170 0 0 {name=l6 sig_type=std_logic lab=Vin}
C {devices/gnd.sym} -400 230 0 0 {name=l7 lab=GND}
C {devices/vsource.sym} -300 200 0 0 {name=VG value=0 savecurrent=false}
C {devices/lab_pin.sym} -300 170 0 0 {name=l8 sig_type=std_logic lab=PGND}
C {devices/gnd.sym} -300 230 0 0 {name=l9 lab=GND}
C {devices/vsource.sym} -200 200 0 0 {name=VH value="PULSE(0 CACE\{vdd\} 5n 1n 1n 98n 200n)" savecurrent=false}
C {devices/lab_pin.sym} -200 170 0 0 {name=l10 sig_type=std_logic lab=Hson}
C {devices/gnd.sym} -200 230 0 0 {name=l11 lab=GND}
C {devices/vsource.sym} -100 200 0 0 {name=VL value="PULSE(0 CACE\{vdd\} 110n 1n 1n 88n 200n)" savecurrent=false}
C {devices/lab_pin.sym} -100 170 0 0 {name=l12 sig_type=std_logic lab=Lson}
C {devices/gnd.sym} -100 230 0 0 {name=l13 lab=GND}
C {devices/ind.sym} 0 200 0 0 {name=LF value="1u ic=0.1" footprint=1206 device=inductor}
C {devices/lab_pin.sym} 0 170 0 0 {name=l14 sig_type=std_logic lab=Sw}
C {devices/lab_pin.sym} 0 230 0 0 {name=l15 sig_type=std_logic lab=Vout}
C {devices/capa.sym} 100 200 0 0 {name=CF m=1 value="CACE\{cf\} ic=0.9" footprint=1206 device="ceramic capacitor"}
C {devices/lab_pin.sym} 100 170 0 0 {name=l16 sig_type=std_logic lab=Vout}
C {devices/gnd.sym} 100 230 0 0 {name=l17 lab=GND}
C {devices/res.sym} 200 200 0 0 {name=RL value=CACE\{rload\} footprint=1206 device=resistor m=1}
C {devices/lab_pin.sym} 200 170 0 0 {name=l18 sig_type=std_logic lab=Vout}
C {devices/gnd.sym} 200 230 0 0 {name=l19 lab=GND}
C {devices/code_shown.sym} 300 -100 0 0 {name=SETUP
simulator=ngspice
only_toplevel=false
value="
.lib CACE\{PDK_ROOT\}/CACE\{PDK\}/libs.tech/ngspice/sky130.lib.spice CACE\{corner\}
.include CACE\{DUT_path\}
.temp CACE\{temperature\}
.option SEED=CACE[CACE\{seed=12345\} + CACE\{iterations=0\}]
.option warn=1
"}
C {devices/code_shown.sym} 300 100 0 0 {name=CONTROL
simulator=ngspice
only_toplevel=false
value="
.control
    tran 0.2n 12u uic
    meas tran vout_avg avg v(vout) from=6u to=12u
    meas tran vout_ripple pp v(vout) from=6u to=12u
    let p_in = -i(VIN) * v(vin)
    meas tran pin avg p_in from=6u to=12u
    let p_out = v(vout) * v(vout) / CACE\{rload\}
    meas tran pout avg p_out from=6u to=12u
    let eff = pout / pin
    meas tran i_vin_peak min i(VIN) from=6u to=12u
    let ipk = -i_vin_peak
    meas tran sw_min min v(sw) from=6u to=12u
    meas tran sw_max max v(sw) from=6u to=12u
    let sw_over = sw_max - CACE\{vdd\}
    echo $&vout_avg $&vout_ripple $&eff $&ipk $&sw_min $&sw_over > CACE\{simpath\}/CACE\{filename\}_CACE\{N\}.data
.endc
"}
