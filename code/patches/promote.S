# "<grade> promoted" message (Function_82085EF8).
# The original copies the message template into a 24-byte stack buffer and
# memcpy's 4 bytes of the grade name over its first two full-width spaces.
# Replace that with sprintf(buf, template, grade) so the template can be
# "Promoted to %s!" and the grade name is inserted whole.
# sprintf (0x82310d90) is defined at link time by build.py.
#   r8  = grade name table, r29 = player state, r31 = message table (0x823457a8)
	.text
	.globl _start
_start:					# 0x820860d8
	lbz	%r6, 0x1139(%r29)	# current grade
	extsb	%r11, %r6
	addi	%r11, %r11, 1
	slwi	%r11, %r11, 2
	lwzx	%r5, %r11, %r8		# grade name
	lwz	%r4, 0x10(%r31)		# template
	addi	%r3, %r1, 0x50		# buffer
	bl	sprintf
