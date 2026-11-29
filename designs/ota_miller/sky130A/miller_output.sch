v {xschem version=3.4.4 file_version=1.2
}
G {}
K {}
V {}
S {}
E {}
T {Miller OTA common-source output stage (sky130A)} -120 -260 0 0 0.4 0.4 {}
C {sky130_fd_pr/pfet_01v8.sym} 0 0 0 0 {name=M6
L=0.5
W=12
nf=4
mult=1
m=1
model=pfet_01v8
spiceprefix=X
}
C {lab_pin.sym} 20 30 0 1 {name=l1 sig_type=std_logic lab=VOUT}
C {lab_pin.sym} -20 0 0 0 {name=l2 sig_type=std_logic lab=VX}
C {lab_pin.sym} 20 -30 0 1 {name=l3 sig_type=std_logic lab=VDD}
C {lab_pin.sym} 20 0 0 1 {name=l4 sig_type=std_logic lab=VDD}
C {sky130_fd_pr/nfet_01v8.sym} 200 0 0 0 {name=M7
L=2
W=12
nf=2
mult=1
m=1
model=nfet_01v8
spiceprefix=X
}
C {lab_pin.sym} 220 -30 0 1 {name=l5 sig_type=std_logic lab=VOUT}
C {lab_pin.sym} 180 0 0 0 {name=l6 sig_type=std_logic lab=VBIAS}
C {lab_pin.sym} 220 30 0 1 {name=l7 sig_type=std_logic lab=VSS}
C {lab_pin.sym} 220 0 0 1 {name=l8 sig_type=std_logic lab=VSS}
C {ipin.sym} -200 -150 0 0 {name=p9 lab=VX}
C {ipin.sym} -200 -90 0 0 {name=p10 lab=VBIAS}
C {opin.sym} -200 -30 0 0 {name=p11 lab=VOUT}
C {iopin.sym} -200 30 0 0 {name=p12 lab=VDD}
C {iopin.sym} -200 90 0 0 {name=p13 lab=VSS}
