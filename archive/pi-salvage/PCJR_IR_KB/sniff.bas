110 def seg
120 for i=0 to 1000: next
125 nmi = peek(&Hb8)
130 if nmi == 0 goto 125
140 print "nmi triggered"
150 end
