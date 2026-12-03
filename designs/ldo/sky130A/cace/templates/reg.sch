v {xschem version=3.4.5 file_version=1.2
}
G {}
K {}
V {}
S {}
E {}
T {LDO regulation for CACE (SIM-2), from one transient of 1.6 ms, because a DC sweep can land on a false solution: start-up at no load, then 1 mA, then 10 mA, then the supply stepped to 1.62 V and to 1.98 V. Each level is read 10 us before the next step. The SETUP and CONTROL blocks follow the CACE ota-5t example (Apache-2.0) shipped in IIC-OSIC-TOOLS.} -200 -260 0 0 0.3 0.3 {}
C {ldo.sym} 0 0 0 0 {name=x1}
C {devices/lab_pin.sym} -150 -20 0 0 {name=l1 sig_type=std_logic lab=Vref}
C {devices/lab_pin.sym} -150 0 0 0 {name=l2 sig_type=std_logic lab=Vb}
C {devices/lab_pin.sym} 150 -20 0 1 {name=l3 sig_type=std_logic lab=Vout}
C {devices/lab_pin.sym} 150 0 0 1 {name=l4 sig_type=std_logic lab=Vin}
C {devices/lab_pin.sym} 150 20 0 1 {name=l5 sig_type=std_logic lab=VSS}
C {devices/vsource.sym} -400 200 0 0 {name=VIN value="PWL(0 0 20u CACE\{vdd\} 960u CACE\{vdd\} 961u 1.62 1280u 1.62 1281u 1.98 1600u 1.98)" savecurrent=false}
C {devices/lab_pin.sym} -400 170 0 0 {name=l6 sig_type=std_logic lab=Vin}
C {devices/gnd.sym} -400 230 0 0 {name=l7 lab=GND}
C {devices/vsource.sym} -300 200 0 0 {name=VSS value=0 savecurrent=false}
C {devices/lab_pin.sym} -300 170 0 0 {name=l8 sig_type=std_logic lab=VSS}
C {devices/gnd.sym} -300 230 0 0 {name=l9 lab=GND}
C {devices/vsource.sym} -200 200 0 0 {name=VR value=CACE\{vref\} savecurrent=false}
C {devices/lab_pin.sym} -200 170 0 0 {name=l10 sig_type=std_logic lab=Vref}
C {devices/gnd.sym} -200 230 0 0 {name=l11 lab=GND}
C {devices/vsource.sym} -100 200 0 0 {name=VB value=CACE\{vbias\} savecurrent=false}
C {devices/lab_pin.sym} -100 170 0 0 {name=l12 sig_type=std_logic lab=Vb}
C {devices/gnd.sym} -100 230 0 0 {name=l13 lab=GND}
C {devices/capa.sym} 0 200 0 0 {name=CL m=1 value=CACE\{cl\} footprint=1206 device="ceramic capacitor"}
C {devices/lab_pin.sym} 0 170 0 0 {name=l14 sig_type=std_logic lab=Vout}
C {devices/gnd.sym} 0 230 0 0 {name=l15 lab=GND}
C {devices/isource.sym} 100 200 0 0 {name=IL value="PWL(0 0 320u 0 321u 1m 640u 1m 641u 10m 1600u 10m)" savecurrent=false}
C {devices/lab_pin.sym} 100 170 0 0 {name=l16 sig_type=std_logic lab=Vout}
C {devices/gnd.sym} 100 230 0 0 {name=l17 lab=GND}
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
    tran 200n 1600u uic
    meas tran vout_0 find v(vout) at=310u
    meas tran iq_a find i(VIN) at=310u
    meas tran vout_1m find v(vout) at=630u
    meas tran vout_10m find v(vout) at=950u
    meas tran vout_lo find v(vout) at=1270u
    meas tran vout_hi find v(vout) at=1590u
    let load_reg = vout_1m - vout_10m
    let line_reg = vout_hi - vout_lo
    let iq = -iq_a
    echo $&vout_10m $&load_reg $&line_reg $&iq > CACE\{simpath\}/CACE\{filename\}_CACE\{N\}.data
.endc
"}
