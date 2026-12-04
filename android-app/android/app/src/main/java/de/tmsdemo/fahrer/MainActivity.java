package de.tmsdemo.fahrer;

import android.Manifest;
import android.content.pm.PackageManager;
import android.os.Build;
import android.os.Bundle;
import androidx.core.app.ActivityCompat;
import androidx.core.content.ContextCompat;
import com.getcapacitor.BridgeActivity;

/**
 * Hülle der Fahrer-App. Die Oberfläche lädt aus der Webapp (siehe capacitor.config.ts).
 * Ab Android 13 wird die Benachrichtigungsberechtigung erfragt, damit die Standortübertragung
 * während der Tour als dauerhafte Benachrichtigung sichtbar ist.
 */
public class MainActivity extends BridgeActivity {

    private static final int REQUEST_NOTIFICATIONS = 1001;

    @Override
    public void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        if (
            Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
            ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            ActivityCompat.requestPermissions(this, new String[] { Manifest.permission.POST_NOTIFICATIONS }, REQUEST_NOTIFICATIONS);
        }
    }
}
