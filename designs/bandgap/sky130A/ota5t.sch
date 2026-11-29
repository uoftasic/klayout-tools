v {xschem version=3.4.4 file_version=1.2
}
G {}
K {}
V {}
S {}
E {}
T {5T OTA: nMOS diff pair, pMOS current-mirror load, nMOS tail (sky130A)} -120 -260 0 0 0.4 0.4 {}
C {sky130_fd_pr/nfet_01v8.sym} 0 0 0 0 {name=M1
L=0.5
W=4
nf=2
mult=1
m=1
model=nfet_01v8
spiceprefix=X
}
C {lab_pin.sym} 20 -30 0 1 {name=l1 sig_type=std_logic lab=N1}
C {lab_pin.sym} -20 0 0 0 {name=l2 sig_type=std_logic lab=VINP}
C {lab_pin.sym} 20 30 0 1 {name=l3 sig_type=std_logic lab=TAIL}
C {lab_pin.sym} 20 0 0 1 {name=l4 sig_type=std_logic lab=VSS}
C {sky130_fd_pr/nfet_01v8.sym} 200 0 0 0 {name=M2
L=0.5
W=4
nf=2
mult=1
m=1
model=nfet_01v8
spiceprefix=X
}
C {lab_pin.sym} 220 -30 0 1 {name=l5 sig_type=std_logic lab=VOUT}
C {lab_pin.sym} 180 0 0 0 {name=l6 sig_type=std_logic lab=VINN}
C {lab_pin.sym} 220 30 0 1 {name=l7 sig_type=std_logic lab=TAIL}
C {lab_pin.sym} 220 0 0 1 {name=l8 sig_type=std_logic lab=VSS}
C {sky130_fd_pr/pfet_01v8.sym} 400 0 0 0 {name=M3
L=1
W=2
nf=2
mult=1
m=1
model=pfet_01v8
spiceprefix=X
}
C {lab_pin.sym} 420 30 0 1 {name=l9 sig_type=std_logic lab=N1}
C {lab_pin.sym} 380 0 0 0 {name=l10 sig_type=std_logic lab=N1}
C {lab_pin.sym} 420 -30 0 1 {name=l11 sig_type=std_logic lab=VDD}
C {lab_pin.sym} 420 0 0 1 {name=l12 sig_type=std_logic lab=VDD}
C {sky130_fd_pr/pfet_01v8.sym} 600 0 0 0 {name=M4
L=1
W=2
nf=2
mult=1
m=1
model=pfet_01v8
spiceprefix=X
}
C {lab_pin.sym} 620 30 0 1 {name=l13 sig_type=std_logic lab=VOUT}
C {lab_pin.sym} 580 0 0 0 {name=l14 sig_type=std_logic lab=N1}
C {lab_pin.sym} 620 -30 0 1 {name=l15 sig_type=std_logic lab=VDD}
C {lab_pin.sym} 620 0 0 1 {name=l16 sig_type=std_logic lab=VDD}
C {sky130_fd_pr/nfet_01v8.sym} 800 0 0 0 {name=M5
L=2
W=4
nf=2
mult=1
m=1
model=nfet_01v8
spiceprefix=X
}
C {lab_pin.sym} 820 -30 0 1 {name=l17 sig_type=std_logic lab=TAIL}
C {lab_pin.sym} 780 0 0 0 {name=l18 sig_type=std_logic lab=VBIAS}
C {lab_pin.sym} 820 30 0 1 {name=l19 sig_type=std_logic lab=VSS}
C {lab_pin.sym} 820 0 0 1 {name=l20 sig_type=std_logic lab=VSS}
C {ipin.sym} -200 -150 0 0 {name=p21 lab=VINP}
C {ipin.sym} -200 -90 0 0 {name=p22 lab=VINN}
C {ipin.sym} -200 -30 0 0 {name=p23 lab=VBIAS}
C {opin.sym} -200 30 0 0 {name=p24 lab=VOUT}
C {iopin.sym} -200 90 0 0 {name=p25 lab=VDD}
C {iopin.sym} -200 150 0 0 {name=p26 lab=VSS}
