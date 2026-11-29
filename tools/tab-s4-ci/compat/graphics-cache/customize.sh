#!/system/bin/sh
[ "$BOOTMODE" = true ] || abort "Install through Magisk app while Android is running."
[ "$(getprop ro.product.model)" = SM-T830 ] || [ "$(getprop ro.product.vendor.model)" = SM-T830 ] || abort "SM-T830 only."
[ "$(getprop ro.build.version.release)" = 17 ] || abort "Android 17 only."
ui_print "Experimental graphics cache compatibility setting."
ui_print "No kernel, freezer, swap or LMKD changes."
ui_print "Disable this module and reboot to restore normal property loading."
set_perm_recursive "$MODPATH" 0 0 0755 0644
