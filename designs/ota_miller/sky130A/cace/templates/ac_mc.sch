v {xschem version=3.4.5 file_version=1.2
}
G {}
K {}
V {}
S {}
E {}
T {Open-loop AC of the Miller OTA for CACE's Monte Carlo (SIM-2; the combined library, whose mc section is complete): the loop is closed at DC through LDC/CAC. The SETUP and CONTROL blocks follow the CACE ota-5t
example (Apache-2.0, Leo Moser) shipped in IIC-OSIC-TOOLS.} -200 -260 0 0 0.3 0.3 {}
C {ota_miller.sym} 0 0 0 0 {name=x1}
C {devices/lab_pin.sym} -150 -20 0 0 {name=l1 sig_type=std_logic lab=Vp}
C {devices/lab_pin.sym} -150 0 0 0 {name=l2 sig_type=std_logic lab=Vn}
C {devices/lab_pin.sym} -150 20 0 0 {name=l3 sig_type=std_logic lab=Vb}
C {devices/lab_pin.sym} 150 -20 0 1 {name=l4 sig_type=std_logic lab=Vout}
C {devices/lab_pin.sym} 150 0 0 1 {name=l5 sig_type=std_logic lab=VDD}
C {devices/lab_pin.sym} 150 20 0 1 {name=l6 sig_type=std_logic lab=VSS}
C {devices/vsource.sym} -400 200 0 0 {name=VDD value=CACE\{vdd\} savecurrent=false}
C {devices/lab_pin.sym} -400 170 0 0 {name=l7 sig_type=std_logic lab=VDD}
C {devices/gnd.sym} -400 230 0 0 {name=l8 lab=GND}
C {devices/vsource.sym} -300 200 0 0 {name=VSS value=0 savecurrent=false}
C {devices/lab_pin.sym} -300 170 0 0 {name=l9 sig_type=std_logic lab=VSS}
C {devices/gnd.sym} -300 230 0 0 {name=l10 lab=GND}
C {devices/vsource.sym} -200 200 0 0 {name=VP value="dc CACE\{vcm\} ac 1" savecurrent=false}
C {devices/lab_pin.sym} -200 170 0 0 {name=l11 sig_type=std_logic lab=Vp}
C {devices/gnd.sym} -200 230 0 0 {name=l12 lab=GND}
C {devices/ind.sym} -100 200 0 0 {name=LDC m=1 value=1G}
C {devices/lab_pin.sym} -100 170 0 0 {name=l13 sig_type=std_logic lab=Vout}
C {devices/lab_pin.sym} -100 230 0 0 {name=l14 sig_type=std_logic lab=Vn}
C {devices/capa.sym} -150 300 0 0 {name=CAC m=1 value=1}
C {devices/lab_pin.sym} -150 270 0 0 {name=l19 sig_type=std_logic lab=Vn}
C {devices/gnd.sym} -150 330 0 0 {name=l20 lab=GND}
C {devices/vsource.sym} 0 200 0 0 {name=VB value=CACE\{vbias\} savecurrent=false}
C {devices/lab_pin.sym} 0 170 0 0 {name=l15 sig_type=std_logic lab=Vb}
C {devices/gnd.sym} 0 230 0 0 {name=l16 lab=GND}
C {devices/capa.sym} 100 200 0 0 {name=CL m=1 value=CACE\{cl\} footprint=1206 device="ceramic capacitor"}
C {devices/lab_pin.sym} 100 170 0 0 {name=l17 sig_type=std_logic lab=Vout}
C {devices/gnd.sym} 100 230 0 0 {name=l18 lab=GND}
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
    ac dec 20 1 100G
    let vout_mag = abs(v(Vout))
    let vout_phase_margin = phase(v(Vout)) * 180/pi + 180
    meas ac A0 find vout_mag at=1
    meas ac UGF when vout_mag=1 fall=1
    meas ac PM find vout_phase_margin when vout_mag=1
    echo $&A0 $&ugf $&PM > CACE\{simpath\}/CACE\{filename\}_CACE\{N\}.data
.endc
"}
