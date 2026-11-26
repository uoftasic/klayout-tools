v {xschem version=3.4.4 file_version=1.2
}
G {}
K {}
V {}
S {}
E {}
T {Buck power stage: pMOS high side, nMOS low side, tapered gate drivers (sky130A)} -120 -260 0 0 0.4 0.4 {}
C {sky130_fd_pr/nfet_01v8.sym} 0 0 0 0 {name=MHN1
L=0.15
W=1
nf=1
mult=1
m=1
model=nfet_01v8
spiceprefix=X
}
C {lab_pin.sym} 20 -30 0 1 {name=l1 sig_type=std_logic lab=H1}
C {lab_pin.sym} -20 0 0 0 {name=l2 sig_type=std_logic lab=HSON}
C {lab_pin.sym} 20 30 0 1 {name=l3 sig_type=std_logic lab=PGND}
C {lab_pin.sym} 20 0 0 1 {name=l4 sig_type=std_logic lab=PGND}
C {sky130_fd_pr/pfet_01v8.sym} 200 0 0 0 {name=MHP1
L=0.15
W=2
nf=1
mult=1
m=1
model=pfet_01v8
spiceprefix=X
}
C {lab_pin.sym} 220 30 0 1 {name=l5 sig_type=std_logic lab=H1}
C {lab_pin.sym} 180 0 0 0 {name=l6 sig_type=std_logic lab=HSON}
C {lab_pin.sym} 220 -30 0 1 {name=l7 sig_type=std_logic lab=VIN}
C {lab_pin.sym} 220 0 0 1 {name=l8 sig_type=std_logic lab=VIN}
C {sky130_fd_pr/nfet_01v8.sym} 400 0 0 0 {name=MHN2
L=0.15
W=6
nf=2
mult=1
m=1
model=nfet_01v8
spiceprefix=X
}
C {lab_pin.sym} 420 -30 0 1 {name=l9 sig_type=std_logic lab=H2}
C {lab_pin.sym} 380 0 0 0 {name=l10 sig_type=std_logic lab=H1}
C {lab_pin.sym} 420 30 0 1 {name=l11 sig_type=std_logic lab=PGND}
C {lab_pin.sym} 420 0 0 1 {name=l12 sig_type=std_logic lab=PGND}
C {sky130_fd_pr/pfet_01v8.sym} 600 0 0 0 {name=MHP2
L=0.15
W=12
nf=4
mult=1
m=1
model=pfet_01v8
spiceprefix=X
}
C {lab_pin.sym} 620 30 0 1 {name=l13 sig_type=std_logic lab=H2}
C {lab_pin.sym} 580 0 0 0 {name=l14 sig_type=std_logic lab=H1}
C {lab_pin.sym} 620 -30 0 1 {name=l15 sig_type=std_logic lab=VIN}
C {lab_pin.sym} 620 0 0 1 {name=l16 sig_type=std_logic lab=VIN}
C {sky130_fd_pr/nfet_01v8.sym} 800 0 0 0 {name=MHN3
L=0.15
W=36
nf=6
mult=1
m=1
model=nfet_01v8
spiceprefix=X
}
C {lab_pin.sym} 820 -30 0 1 {name=l17 sig_type=std_logic lab=PGH}
C {lab_pin.sym} 780 0 0 0 {name=l18 sig_type=std_logic lab=H2}
C {lab_pin.sym} 820 30 0 1 {name=l19 sig_type=std_logic lab=PGND}
C {lab_pin.sym} 820 0 0 1 {name=l20 sig_type=std_logic lab=PGND}
C {sky130_fd_pr/pfet_01v8.sym} 1000 0 0 0 {name=MHP3
L=0.15
W=72
nf=12
mult=1
m=1
model=pfet_01v8
spiceprefix=X
}
C {lab_pin.sym} 1020 30 0 1 {name=l21 sig_type=std_logic lab=PGH}
C {lab_pin.sym} 980 0 0 0 {name=l22 sig_type=std_logic lab=H2}
C {lab_pin.sym} 1020 -30 0 1 {name=l23 sig_type=std_logic lab=VIN}
C {lab_pin.sym} 1020 0 0 1 {name=l24 sig_type=std_logic lab=VIN}
C {sky130_fd_pr/nfet_01v8.sym} 1200 0 0 0 {name=MLN1
L=0.15
W=2
nf=1
mult=1
m=1
model=nfet_01v8
spiceprefix=X
}
C {lab_pin.sym} 1220 -30 0 1 {name=l25 sig_type=std_logic lab=L1}
C {lab_pin.sym} 1180 0 0 0 {name=l26 sig_type=std_logic lab=LSON}
C {lab_pin.sym} 1220 30 0 1 {name=l27 sig_type=std_logic lab=PGND}
C {lab_pin.sym} 1220 0 0 1 {name=l28 sig_type=std_logic lab=PGND}
C {sky130_fd_pr/pfet_01v8.sym} 1400 0 0 0 {name=MLP1
L=0.15
W=4
nf=1
mult=1
m=1
model=pfet_01v8
spiceprefix=X
}
C {lab_pin.sym} 1420 30 0 1 {name=l29 sig_type=std_logic lab=L1}
C {lab_pin.sym} 1380 0 0 0 {name=l30 sig_type=std_logic lab=LSON}
C {lab_pin.sym} 1420 -30 0 1 {name=l31 sig_type=std_logic lab=VIN}
C {lab_pin.sym} 1420 0 0 1 {name=l32 sig_type=std_logic lab=VIN}
C {sky130_fd_pr/nfet_01v8.sym} 1600 0 0 0 {name=MLN2
L=0.15
W=20
nf=4
mult=1
m=1
model=nfet_01v8
spiceprefix=X
}
C {lab_pin.sym} 1620 -30 0 1 {name=l33 sig_type=std_logic lab=NGL}
C {lab_pin.sym} 1580 0 0 0 {name=l34 sig_type=std_logic lab=L1}
C {lab_pin.sym} 1620 30 0 1 {name=l35 sig_type=std_logic lab=PGND}
C {lab_pin.sym} 1620 0 0 1 {name=l36 sig_type=std_logic lab=PGND}
C {sky130_fd_pr/pfet_01v8.sym} 1800 0 0 0 {name=MLP2
L=0.15
W=40
nf=8
mult=1
m=1
model=pfet_01v8
spiceprefix=X
}
C {lab_pin.sym} 1820 30 0 1 {name=l37 sig_type=std_logic lab=NGL}
C {lab_pin.sym} 1780 0 0 0 {name=l38 sig_type=std_logic lab=L1}
C {lab_pin.sym} 1820 -30 0 1 {name=l39 sig_type=std_logic lab=VIN}
C {lab_pin.sym} 1820 0 0 1 {name=l40 sig_type=std_logic lab=VIN}
C {sky130_fd_pr/pfet_01v8.sym} 2000 0 0 0 {name=MPH
L=0.15
W=100
nf=20
mult=20
m=20
model=pfet_01v8
spiceprefix=X
}
C {lab_pin.sym} 2020 30 0 1 {name=l41 sig_type=std_logic lab=SW}
C {lab_pin.sym} 1980 0 0 0 {name=l42 sig_type=std_logic lab=PGH}
C {lab_pin.sym} 2020 -30 0 1 {name=l43 sig_type=std_logic lab=VIN}
C {lab_pin.sym} 2020 0 0 1 {name=l44 sig_type=std_logic lab=VIN}
C {sky130_fd_pr/nfet_01v8.sym} 2200 0 0 0 {name=MNL
L=0.15
W=100
nf=20
mult=10
m=10
model=nfet_01v8
spiceprefix=X
}
C {lab_pin.sym} 2220 -30 0 1 {name=l45 sig_type=std_logic lab=SW}
C {lab_pin.sym} 2180 0 0 0 {name=l46 sig_type=std_logic lab=NGL}
C {lab_pin.sym} 2220 30 0 1 {name=l47 sig_type=std_logic lab=PGND}
C {lab_pin.sym} 2220 0 0 1 {name=l48 sig_type=std_logic lab=PGND}
C {ipin.sym} -200 -150 0 0 {name=p49 lab=HSON}
C {ipin.sym} -200 -90 0 0 {name=p50 lab=LSON}
C {opin.sym} -200 -30 0 0 {name=p51 lab=SW}
C {iopin.sym} -200 30 0 0 {name=p52 lab=VIN}
C {iopin.sym} -200 90 0 0 {name=p53 lab=PGND}
