v {xschem version=3.4.4 file_version=1.2
}
G {}
K {}
V {}
S {}
E {}
C {sky130_fd_pr/nfet_01v8.sym} 0 0 0 0 {name=M1
L=0.15
W=WN
nf=1
mult=1
m=1
model=nfet_01v8
spiceprefix=X
}
C {lab_pin.sym} 20 -30 0 1 {name=l00 sig_type=std_logic lab=out}
C {lab_pin.sym} -20 0 0 0 {name=l01 sig_type=std_logic lab=in}
C {lab_pin.sym} 20 30 0 1 {name=l02 sig_type=std_logic lab=vss}
C {lab_pin.sym} 20 0 0 1 {name=l03 sig_type=std_logic lab=vss}
C {sky130_fd_pr/pfet_01v8.sym} 200 0 0 0 {name=M2
L=0.15
W='WN*2'
nf=1
mult=1
m=1
model=pfet_01v8
spiceprefix=X
}
C {lab_pin.sym} 220 30 0 1 {name=l2000 sig_type=std_logic lab=out}
C {lab_pin.sym} 180 0 0 0 {name=l2001 sig_type=std_logic lab=in}
C {lab_pin.sym} 220 -30 0 1 {name=l2002 sig_type=std_logic lab=vdd}
C {lab_pin.sym} 220 0 0 1 {name=l2003 sig_type=std_logic lab=vdd}
C {ipin.sym} -200 -100 0 0 {name=p1 lab=in}
C {opin.sym} -200 -60 0 0 {name=p2 lab=out}
C {iopin.sym} -200 -20 0 0 {name=p3 lab=vdd}
C {iopin.sym} -200 20 0 0 {name=p4 lab=vss}
