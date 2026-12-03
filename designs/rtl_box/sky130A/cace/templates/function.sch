v {xschem version=3.4.5 file_version=1.2
}
G {}
K {}
V {}
S {}
E {}
T {Mixed-signal top for CACE (SIM-2). IN[1] to IN[14] rise one after the other, 80 ns apart (50 MHz clock, four cycles each), then fall together while AIN rises: the code goes 1, 2, .. 15, then 0, and each code is read 3 ns before the next step. The encoder is thermometer_gl.spice with the schematic view, the layout's own transistors with rcx.} -300 -330 0 0 0.3 0.3 {}
C {mixed_top.sym} 0 0 0 0 {name=x1}
C {devices/lab_pin.sym} -150 -30 0 0 {name=l1 sig_type=std_logic lab=AIN}
C {devices/lab_pin.sym} -150 -10 0 0 {name=l2 sig_type=std_logic lab=CLK}
C {devices/lab_pin.sym} -150 10 0 0 {name=l3 sig_type=std_logic lab=IN[14:1]}
C {devices/lab_pin.sym} 150 -30 0 1 {name=l4 sig_type=std_logic lab=OUT[3:0]}
C {devices/lab_pin.sym} 150 -10 0 1 {name=l5 sig_type=std_logic lab=AVDD}
C {devices/lab_pin.sym} 150 10 0 1 {name=l6 sig_type=std_logic lab=DVDD}
C {devices/lab_pin.sym} 150 30 0 1 {name=l7 sig_type=std_logic lab=VSS}
C {devices/vsource.sym} -700 200 0 0 {name=VAVDD value=CACE\{vdd\} savecurrent=false}
C {devices/lab_pin.sym} -700 170 0 0 {name=l8 sig_type=std_logic lab=AVDD}
C {devices/gnd.sym} -700 230 0 0 {name=g9 lab=GND}
C {devices/vsource.sym} -600 200 0 0 {name=VDVDD value=CACE\{vdd\} savecurrent=false}
C {devices/lab_pin.sym} -600 170 0 0 {name=l10 sig_type=std_logic lab=DVDD}
C {devices/gnd.sym} -600 230 0 0 {name=g11 lab=GND}
C {devices/vsource.sym} -500 200 0 0 {name=VSS value=0 savecurrent=false}
C {devices/lab_pin.sym} -500 170 0 0 {name=l12 sig_type=std_logic lab=VSS}
C {devices/gnd.sym} -500 230 0 0 {name=g13 lab=GND}
C {devices/vsource.sym} -400 200 0 0 {name=VCLK value="PULSE(0 CACE\{vdd\} 10n 100p 100p 9.9n 20n)" savecurrent=false}
C {devices/lab_pin.sym} -400 170 0 0 {name=l14 sig_type=std_logic lab=CLK}
C {devices/gnd.sym} -400 230 0 0 {name=g15 lab=GND}
C {devices/vsource.sym} -300 200 0 0 {name=VAIN value="PULSE(0 CACE\{vdd\} 1200n 100p 100p 10u 20u)" savecurrent=false}
C {devices/lab_pin.sym} -300 170 0 0 {name=l16 sig_type=std_logic lab=AIN}
C {devices/gnd.sym} -300 230 0 0 {name=g17 lab=GND}
C {devices/vsource.sym} -200 200 0 0 {name=VI1 value="PULSE(0 CACE\{vdd\} 80n 100p 100p 1120n 10u)" savecurrent=false}
C {devices/lab_pin.sym} -200 170 0 0 {name=l18 sig_type=std_logic lab=IN[1]}
C {devices/gnd.sym} -200 230 0 0 {name=g19 lab=GND}
C {devices/vsource.sym} -100 200 0 0 {name=VI2 value="PULSE(0 CACE\{vdd\} 160n 100p 100p 1040n 10u)" savecurrent=false}
C {devices/lab_pin.sym} -100 170 0 0 {name=l20 sig_type=std_logic lab=IN[2]}
C {devices/gnd.sym} -100 230 0 0 {name=g21 lab=GND}
C {devices/vsource.sym} 0 200 0 0 {name=VI3 value="PULSE(0 CACE\{vdd\} 240n 100p 100p 960n 10u)" savecurrent=false}
C {devices/lab_pin.sym} 0 170 0 0 {name=l22 sig_type=std_logic lab=IN[3]}
C {devices/gnd.sym} 0 230 0 0 {name=g23 lab=GND}
C {devices/vsource.sym} 100 200 0 0 {name=VI4 value="PULSE(0 CACE\{vdd\} 320n 100p 100p 880n 10u)" savecurrent=false}
C {devices/lab_pin.sym} 100 170 0 0 {name=l24 sig_type=std_logic lab=IN[4]}
C {devices/gnd.sym} 100 230 0 0 {name=g25 lab=GND}
C {devices/vsource.sym} 200 200 0 0 {name=VI5 value="PULSE(0 CACE\{vdd\} 400n 100p 100p 800n 10u)" savecurrent=false}
C {devices/lab_pin.sym} 200 170 0 0 {name=l26 sig_type=std_logic lab=IN[5]}
C {devices/gnd.sym} 200 230 0 0 {name=g27 lab=GND}
C {devices/vsource.sym} -700 400 0 0 {name=VI6 value="PULSE(0 CACE\{vdd\} 480n 100p 100p 720n 10u)" savecurrent=false}
C {devices/lab_pin.sym} -700 370 0 0 {name=l28 sig_type=std_logic lab=IN[6]}
C {devices/gnd.sym} -700 430 0 0 {name=g29 lab=GND}
C {devices/vsource.sym} -600 400 0 0 {name=VI7 value="PULSE(0 CACE\{vdd\} 560n 100p 100p 640n 10u)" savecurrent=false}
C {devices/lab_pin.sym} -600 370 0 0 {name=l30 sig_type=std_logic lab=IN[7]}
C {devices/gnd.sym} -600 430 0 0 {name=g31 lab=GND}
C {devices/vsource.sym} -500 400 0 0 {name=VI8 value="PULSE(0 CACE\{vdd\} 640n 100p 100p 560n 10u)" savecurrent=false}
C {devices/lab_pin.sym} -500 370 0 0 {name=l32 sig_type=std_logic lab=IN[8]}
C {devices/gnd.sym} -500 430 0 0 {name=g33 lab=GND}
C {devices/vsource.sym} -400 400 0 0 {name=VI9 value="PULSE(0 CACE\{vdd\} 720n 100p 100p 480n 10u)" savecurrent=false}
C {devices/lab_pin.sym} -400 370 0 0 {name=l34 sig_type=std_logic lab=IN[9]}
C {devices/gnd.sym} -400 430 0 0 {name=g35 lab=GND}
C {devices/vsource.sym} -300 400 0 0 {name=VI10 value="PULSE(0 CACE\{vdd\} 800n 100p 100p 400n 10u)" savecurrent=false}
C {devices/lab_pin.sym} -300 370 0 0 {name=l36 sig_type=std_logic lab=IN[10]}
C {devices/gnd.sym} -300 430 0 0 {name=g37 lab=GND}
C {devices/vsource.sym} -200 400 0 0 {name=VI11 value="PULSE(0 CACE\{vdd\} 880n 100p 100p 320n 10u)" savecurrent=false}
C {devices/lab_pin.sym} -200 370 0 0 {name=l38 sig_type=std_logic lab=IN[11]}
C {devices/gnd.sym} -200 430 0 0 {name=g39 lab=GND}
C {devices/vsource.sym} -100 400 0 0 {name=VI12 value="PULSE(0 CACE\{vdd\} 960n 100p 100p 240n 10u)" savecurrent=false}
C {devices/lab_pin.sym} -100 370 0 0 {name=l40 sig_type=std_logic lab=IN[12]}
C {devices/gnd.sym} -100 430 0 0 {name=g41 lab=GND}
C {devices/vsource.sym} 0 400 0 0 {name=VI13 value="PULSE(0 CACE\{vdd\} 1040n 100p 100p 160n 10u)" savecurrent=false}
C {devices/lab_pin.sym} 0 370 0 0 {name=l42 sig_type=std_logic lab=IN[13]}
C {devices/gnd.sym} 0 430 0 0 {name=g43 lab=GND}
C {devices/vsource.sym} 100 400 0 0 {name=VI14 value="PULSE(0 CACE\{vdd\} 1120n 100p 100p 80n 10u)" savecurrent=false}
C {devices/lab_pin.sym} 100 370 0 0 {name=l44 sig_type=std_logic lab=IN[14]}
C {devices/gnd.sym} 100 430 0 0 {name=g45 lab=GND}
C {devices/capa.sym} 400 200 0 0 {name=CL0 m=1 value=10f footprint=1206 device="ceramic capacitor"}
C {devices/lab_pin.sym} 400 170 0 0 {name=l46 sig_type=std_logic lab=OUT[0]}
C {devices/gnd.sym} 400 230 0 0 {name=g47 lab=GND}
C {devices/capa.sym} 500 200 0 0 {name=CL1 m=1 value=10f footprint=1206 device="ceramic capacitor"}
C {devices/lab_pin.sym} 500 170 0 0 {name=l48 sig_type=std_logic lab=OUT[1]}
C {devices/gnd.sym} 500 230 0 0 {name=g49 lab=GND}
C {devices/capa.sym} 600 200 0 0 {name=CL2 m=1 value=10f footprint=1206 device="ceramic capacitor"}
C {devices/lab_pin.sym} 600 170 0 0 {name=l50 sig_type=std_logic lab=OUT[2]}
C {devices/gnd.sym} 600 230 0 0 {name=g51 lab=GND}
C {devices/capa.sym} 700 200 0 0 {name=CL3 m=1 value=10f footprint=1206 device="ceramic capacitor"}
C {devices/lab_pin.sym} 700 170 0 0 {name=l52 sig_type=std_logic lab=OUT[3]}
C {devices/gnd.sym} 700 230 0 0 {name=g53 lab=GND}
C {devices/code_shown.sym} 300 -150 0 0 {name=SETUP
simulator=ngspice
only_toplevel=false
value="
.lib CACE\{PDK_ROOT\}/CACE\{PDK\}/libs.tech/ngspice/sky130.lib.spice CACE\{corner\}
.include CACE\{PDK_ROOT\}/CACE\{PDK\}/libs.ref/sky130_fd_sc_hd/spice/sky130_fd_sc_hd.spice
.include CACE\{root\}/thermometer_gl.spice
.include CACE\{DUT_path\}
.temp CACE\{temperature\}
.option SEED=CACE[CACE\{seed=12345\} + CACE\{iterations=0\}]
.option warn=1
"}
C {devices/code_shown.sym} 300 150 0 0 {name=CONTROL
simulator=ngspice
only_toplevel=false
value="
.control
    tran 100p 1300n
    meas tran o_0_0 find v(out[0]) at=77n
    meas tran o_0_1 find v(out[1]) at=77n
    meas tran o_0_2 find v(out[2]) at=77n
    meas tran o_0_3 find v(out[3]) at=77n
    let c_0 = (o_0_0 > CACE\{vdd\}/2) + 2*(o_0_1 > CACE\{vdd\}/2) + 4*(o_0_2 > CACE\{vdd\}/2) + 8*(o_0_3 > CACE\{vdd\}/2)
    let e_0 = abs(c_0 - 1) > 0.5
    meas tran o_1_0 find v(out[0]) at=157n
    meas tran o_1_1 find v(out[1]) at=157n
    meas tran o_1_2 find v(out[2]) at=157n
    meas tran o_1_3 find v(out[3]) at=157n
    let c_1 = (o_1_0 > CACE\{vdd\}/2) + 2*(o_1_1 > CACE\{vdd\}/2) + 4*(o_1_2 > CACE\{vdd\}/2) + 8*(o_1_3 > CACE\{vdd\}/2)
    let e_1 = abs(c_1 - 2) > 0.5
    meas tran o_2_0 find v(out[0]) at=237n
    meas tran o_2_1 find v(out[1]) at=237n
    meas tran o_2_2 find v(out[2]) at=237n
    meas tran o_2_3 find v(out[3]) at=237n
    let c_2 = (o_2_0 > CACE\{vdd\}/2) + 2*(o_2_1 > CACE\{vdd\}/2) + 4*(o_2_2 > CACE\{vdd\}/2) + 8*(o_2_3 > CACE\{vdd\}/2)
    let e_2 = abs(c_2 - 3) > 0.5
    meas tran o_3_0 find v(out[0]) at=317n
    meas tran o_3_1 find v(out[1]) at=317n
    meas tran o_3_2 find v(out[2]) at=317n
    meas tran o_3_3 find v(out[3]) at=317n
    let c_3 = (o_3_0 > CACE\{vdd\}/2) + 2*(o_3_1 > CACE\{vdd\}/2) + 4*(o_3_2 > CACE\{vdd\}/2) + 8*(o_3_3 > CACE\{vdd\}/2)
    let e_3 = abs(c_3 - 4) > 0.5
    meas tran o_4_0 find v(out[0]) at=397n
    meas tran o_4_1 find v(out[1]) at=397n
    meas tran o_4_2 find v(out[2]) at=397n
    meas tran o_4_3 find v(out[3]) at=397n
    let c_4 = (o_4_0 > CACE\{vdd\}/2) + 2*(o_4_1 > CACE\{vdd\}/2) + 4*(o_4_2 > CACE\{vdd\}/2) + 8*(o_4_3 > CACE\{vdd\}/2)
    let e_4 = abs(c_4 - 5) > 0.5
    meas tran o_5_0 find v(out[0]) at=477n
    meas tran o_5_1 find v(out[1]) at=477n
    meas tran o_5_2 find v(out[2]) at=477n
    meas tran o_5_3 find v(out[3]) at=477n
    let c_5 = (o_5_0 > CACE\{vdd\}/2) + 2*(o_5_1 > CACE\{vdd\}/2) + 4*(o_5_2 > CACE\{vdd\}/2) + 8*(o_5_3 > CACE\{vdd\}/2)
    let e_5 = abs(c_5 - 6) > 0.5
    meas tran o_6_0 find v(out[0]) at=557n
    meas tran o_6_1 find v(out[1]) at=557n
    meas tran o_6_2 find v(out[2]) at=557n
    meas tran o_6_3 find v(out[3]) at=557n
    let c_6 = (o_6_0 > CACE\{vdd\}/2) + 2*(o_6_1 > CACE\{vdd\}/2) + 4*(o_6_2 > CACE\{vdd\}/2) + 8*(o_6_3 > CACE\{vdd\}/2)
    let e_6 = abs(c_6 - 7) > 0.5
    meas tran o_7_0 find v(out[0]) at=637n
    meas tran o_7_1 find v(out[1]) at=637n
    meas tran o_7_2 find v(out[2]) at=637n
    meas tran o_7_3 find v(out[3]) at=637n
    let c_7 = (o_7_0 > CACE\{vdd\}/2) + 2*(o_7_1 > CACE\{vdd\}/2) + 4*(o_7_2 > CACE\{vdd\}/2) + 8*(o_7_3 > CACE\{vdd\}/2)
    let e_7 = abs(c_7 - 8) > 0.5
    meas tran o_8_0 find v(out[0]) at=717n
    meas tran o_8_1 find v(out[1]) at=717n
    meas tran o_8_2 find v(out[2]) at=717n
    meas tran o_8_3 find v(out[3]) at=717n
    let c_8 = (o_8_0 > CACE\{vdd\}/2) + 2*(o_8_1 > CACE\{vdd\}/2) + 4*(o_8_2 > CACE\{vdd\}/2) + 8*(o_8_3 > CACE\{vdd\}/2)
    let e_8 = abs(c_8 - 9) > 0.5
    meas tran o_9_0 find v(out[0]) at=797n
    meas tran o_9_1 find v(out[1]) at=797n
    meas tran o_9_2 find v(out[2]) at=797n
    meas tran o_9_3 find v(out[3]) at=797n
    let c_9 = (o_9_0 > CACE\{vdd\}/2) + 2*(o_9_1 > CACE\{vdd\}/2) + 4*(o_9_2 > CACE\{vdd\}/2) + 8*(o_9_3 > CACE\{vdd\}/2)
    let e_9 = abs(c_9 - 10) > 0.5
    meas tran o_10_0 find v(out[0]) at=877n
    meas tran o_10_1 find v(out[1]) at=877n
    meas tran o_10_2 find v(out[2]) at=877n
    meas tran o_10_3 find v(out[3]) at=877n
    let c_10 = (o_10_0 > CACE\{vdd\}/2) + 2*(o_10_1 > CACE\{vdd\}/2) + 4*(o_10_2 > CACE\{vdd\}/2) + 8*(o_10_3 > CACE\{vdd\}/2)
    let e_10 = abs(c_10 - 11) > 0.5
    meas tran o_11_0 find v(out[0]) at=957n
    meas tran o_11_1 find v(out[1]) at=957n
    meas tran o_11_2 find v(out[2]) at=957n
    meas tran o_11_3 find v(out[3]) at=957n
    let c_11 = (o_11_0 > CACE\{vdd\}/2) + 2*(o_11_1 > CACE\{vdd\}/2) + 4*(o_11_2 > CACE\{vdd\}/2) + 8*(o_11_3 > CACE\{vdd\}/2)
    let e_11 = abs(c_11 - 12) > 0.5
    meas tran o_12_0 find v(out[0]) at=1037n
    meas tran o_12_1 find v(out[1]) at=1037n
    meas tran o_12_2 find v(out[2]) at=1037n
    meas tran o_12_3 find v(out[3]) at=1037n
    let c_12 = (o_12_0 > CACE\{vdd\}/2) + 2*(o_12_1 > CACE\{vdd\}/2) + 4*(o_12_2 > CACE\{vdd\}/2) + 8*(o_12_3 > CACE\{vdd\}/2)
    let e_12 = abs(c_12 - 13) > 0.5
    meas tran o_13_0 find v(out[0]) at=1117n
    meas tran o_13_1 find v(out[1]) at=1117n
    meas tran o_13_2 find v(out[2]) at=1117n
    meas tran o_13_3 find v(out[3]) at=1117n
    let c_13 = (o_13_0 > CACE\{vdd\}/2) + 2*(o_13_1 > CACE\{vdd\}/2) + 4*(o_13_2 > CACE\{vdd\}/2) + 8*(o_13_3 > CACE\{vdd\}/2)
    let e_13 = abs(c_13 - 14) > 0.5
    meas tran o_14_0 find v(out[0]) at=1197n
    meas tran o_14_1 find v(out[1]) at=1197n
    meas tran o_14_2 find v(out[2]) at=1197n
    meas tran o_14_3 find v(out[3]) at=1197n
    let c_14 = (o_14_0 > CACE\{vdd\}/2) + 2*(o_14_1 > CACE\{vdd\}/2) + 4*(o_14_2 > CACE\{vdd\}/2) + 8*(o_14_3 > CACE\{vdd\}/2)
    let e_14 = abs(c_14 - 15) > 0.5
    meas tran o_15_0 find v(out[0]) at=1277n
    meas tran o_15_1 find v(out[1]) at=1277n
    meas tran o_15_2 find v(out[2]) at=1277n
    meas tran o_15_3 find v(out[3]) at=1277n
    let c_15 = (o_15_0 > CACE\{vdd\}/2) + 2*(o_15_1 > CACE\{vdd\}/2) + 4*(o_15_2 > CACE\{vdd\}/2) + 8*(o_15_3 > CACE\{vdd\}/2)
    let e_15 = abs(c_15 - 0) > 0.5
    let errors = e_0 + e_1 + e_2 + e_3 + e_4 + e_5 + e_6 + e_7 + e_8 + e_9 + e_10 + e_11 + e_12 + e_13 + e_14 + e_15
    meas tran tcq trig v(clk) val=CACE\{vdd\}/2 rise=6 targ v(out[1]) val=CACE\{vdd\}/2 td=100n rise=1
    meas tran idd avg i(VDVDD) from=620n to=1180n
    meas tran iaa avg i(VAVDD) from=620n to=1180n
    let idvdd = -idd
    let iavdd = -iaa
    echo $&errors $&tcq $&idvdd $&iavdd > CACE\{simpath\}/CACE\{filename\}_CACE\{N\}.data
.endc
"}
