v {xschem version=3.4.8RC file_version=1.3}
G {}
K {}
V {}
S {}
F {}
E {}
C {miller_input.sym} 0 0 0 0 {name=xinput}
C {lab_pin.sym} -50 -30 0 0 {name=lmiller_input_0 lab=VINP}
C {lab_pin.sym} -50 0 0 0 {name=lmiller_input_1 lab=VINN}
C {lab_pin.sym} -50 30 0 0 {name=lmiller_input_2 lab=VBIAS}
C {lab_pin.sym} 50 0 0 1 {name=lmiller_input_3 lab=VX}
C {lab_pin.sym} 0 -40 0 0 {name=lmiller_input_4 lab=VDD}
C {lab_pin.sym} 0 40 0 0 {name=lmiller_input_5 lab=VSS}
C {miller_output.sym} 250 0 0 0 {name=xoutput}
C {lab_pin.sym} 200 -30 0 0 {name=lmiller_output_0 lab=VX}
C {lab_pin.sym} 200 30 0 0 {name=lmiller_output_1 lab=VBIAS}
C {lab_pin.sym} 300 0 0 1 {name=lmiller_output_2 lab=VOUT}
C {lab_pin.sym} 250 -40 0 0 {name=lmiller_output_3 lab=VDD}
C {lab_pin.sym} 250 40 0 0 {name=lmiller_output_4 lab=VSS}
C {sky130_fd_pr/cap_mim_m3_1.sym} 125 120 0 0 {name=CC model=cap_mim_m3_1 W=30 L=30 MF=1 spiceprefix=X}
C {lab_pin.sym} 125 90 0 0 {name=lCC_0 lab=VX}
C {lab_pin.sym} 125 150 0 1 {name=lCC_1 lab=VOUT}
C {ipin.sym} -170 -60 0 0 {name=p0 lab=VINP}
C {ipin.sym} -170 -35 0 0 {name=p1 lab=VINN}
C {ipin.sym} -170 -10 0 0 {name=p2 lab=VBIAS}
C {opin.sym} -170 15 0 0 {name=p3 lab=VOUT}
C {iopin.sym} -170 40 0 0 {name=p4 lab=VDD}
C {iopin.sym} -170 65 0 0 {name=p5 lab=VSS}
