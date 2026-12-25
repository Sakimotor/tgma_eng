# Force Unlock: the mode-unlock check (called with a mode bit, e.g. 0x4000)
# always answers "unlocked", so every offline mode is available.
	.text
	.globl _start
_start:					# 0x8208cf98
	li	%r3, 1
	blr
