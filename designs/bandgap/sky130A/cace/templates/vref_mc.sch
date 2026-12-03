v {xschem version=3.4.5 file_version=1.2
}
G {}
K {}
V {}
S {}
E {}
T {Bandgap reference for CACE's Monte Carlo (SIM-2; the combined library, whose mc section is complete): VDD ramps up, VREF is read once settled, at one temperature, corner and
supply per run. (A DC temperature sweep depends on ngspice's settings: this circuit has more than one DC
solution.) The SETUP block follows the CACE ota-5t example (Apache-2.0) shipped in IIC-OSIC-TOOLS.} -200 -260 0 0 0.3 0.3 {}
C {bandgap.sym} 0 0 0 0 {name=x1}
C {devices/lab_pin.sym} 150 -20 0 1 {name=l1 sig_type=std_logic lab=VDD}
C {devices/lab_pin.sym} 150 0 0 1 {name=l2 sig_type=std_logic lab=VSS}
C {devices/lab_pin.sym} 150 20 0 1 {name=l3 sig_type=std_logic lab=Vref}
C {devices/vsource.sym} -400 200 0 0 {name=VDD value="dc CACE\{vdd\} pwl(0 0 10u CACE\{vdd\})" savecurrent=false}
C {devices/lab_pin.sym} -400 170 0 0 {name=l4 sig_type=std_logic lab=VDD}
C {devices/gnd.sym} -400 230 0 0 {name=l5 lab=GND}
C {devices/vsource.sym} -300 200 0 0 {name=VSS value=0 savecurrent=false}
C {devices/lab_pin.sym} -300 170 0 0 {name=l6 sig_type=std_logic lab=VSS}
C {devices/gnd.sym} -300 230 0 0 {name=l7 lab=GND}
C {devices/capa.sym} -200 200 0 0 {name=CL m=1 value=CACE\{cl\} footprint=1206 device="ceramic capacitor"}
C {devices/lab_pin.sym} -200 170 0 0 {name=l8 sig_type=std_logic lab=Vref}
C {devices/gnd.sym} -200 230 0 0 {name=l9 lab=GND}
C {devices/code_shown.sym} 300 -100 0 0 {name=SETUP
simulator=ngspice
only_toplevel=false
value="
.lib CACE\{PDK_ROOT\}/CACE\{PDK\}/libs.tech/combined/sky130.lib.spice CACE\{corner\}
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
    tran 100n 150u uic
    meas tran vsettled find v(Vref) at=140u
    meas tran ripple pp v(Vref) from=80u to=150u
    echo $&vsettled $&ripple > CACE\{simpath\}/CACE\{filename\}_CACE\{N\}.data
.endc
"}
