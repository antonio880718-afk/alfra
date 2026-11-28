import React, { createContext, useContext, useState, useEffect } from 'react';
import {
    createUserWithEmailAndPassword,
    signInWithEmailAndPassword,
    signOut,
    onAuthStateChanged,
    sendPasswordResetEmail,
} from 'firebase/auth';
import { doc, getDoc, setDoc, updateDoc, onSnapshot, collection, query, where, getDocs, arrayUnion } from 'firebase/firestore';
import { auth, db } from '../lib/firebase';
import { PushNotifications } from '@capacitor/push-notifications';
import { Capacitor } from '@capacitor/core';

import { sincronizarBajasStaff } from '../services/staffService';
import { reproducirSonidoNotificacion } from '../services/notificationService';
const AuthContext = createContext({});

// ─── Colección 'usuarios' en Firestore ──────────────────────────────────────
// Estructura: { uid, email, role: 'Administrador'|'Recepcionista'|'Especialista'|'Paciente'|'Limpieza', nombre }
const getUserData = async (uid) => {
    try {
        const snap = await getDoc(doc(db, 'usuarios', uid));
        if (snap.exists()) return snap.data();
        return null;
    } catch { return null; }
};

export function AuthProvider({ children }) {
    const [currentUser, setCurrentUser] = useState(null);
    const [userRole, setUserRole] = useState(null);
    const [loading, setLoading] = useState(true);
    const [debeCambiarPassword, setDebeCambiarPassword] = useState(false);

    // ── Escuchar estado real de Firebase Auth ──────────────────────────────
    useEffect(() => {
        // 1. Intentar sesión real de Firebase Auth
        const unsubscribe = onAuthStateChanged(auth, async (user) => {
            if (user) {
                setCurrentUser(user);
                
                const masterAdmins = [
                    'antonio880718@gmail.com',
                    'alejandra291714@gmail.com',
                    'aleja291714@gmail.com',
                    'arodriguez@alfra.com',
                    'admin@alfra.com'
                ];
                
                const emailLow = user.email ? user.email.toLowerCase().trim() : '';
                
                if (masterAdmins.includes(emailLow)) {
                    setUserRole('Administrador');
                    localStorage.removeItem('mockRole');
                    registerPushNotifications(user.uid);
                    // Sincronizar bajas al iniciar sesion de master admin
                    sincronizarBajasStaff().catch(() => {});
                } else {
                    // 1. Buscar y verificar el rol y estatus en Firestore
                    const userData = await getUserData(user.uid);

                    // REGLA DE BLOQUEO ESTRICTO: Si el usuario fue dado de baja o bloqueado, expulsarlo de inmediato
                    if (userData?.bloqueado === true || userData?.activo === false || userData?.eliminado === true || userData?.role === 'Inactivo') {
                        console.warn('[AUTH] Bloqueo de sesion: usuario dado de baja', user.uid);
                        sessionStorage.setItem('loginError', 'ACCESO DENEGADO: Tu cuenta de colaborador ha sido dada de baja por la administracion de Clinica ALFRA.');
                        await signOut(auth);
                        localStorage.clear();
                        setCurrentUser(null);
                        setUserRole(null);
                        setLoading(false);
                        return;
                    }

                    // 2. Verificar en staff de manera insensible a mayusculas y por UID
                    let estaEliminadoEnStaff = false;
                    try {
                        const { collection, getDocs, query: fsQuery, where: fsWhere, doc: fsDoc, updateDoc: fsUpdateDoc } = await import('firebase/firestore');
                        
                        // Verificar por UID
                        if (user.uid) {
                            const qStaffUid = fsQuery(collection(db, 'staff'), fsWhere('uid', '==', user.uid));
                            const snapStaffUid = await getDocs(qStaffUid);
                            for (const d of snapStaffUid.docs) {
                                const st = d.data();
                                if (st.eliminado === true || st.estatus === 'Eliminado' || st.activo === false) {
                                    estaEliminadoEnStaff = true;
                                    break;
                                }
                            }
                        }

                        // Verificar por email case-insensitive
                        if (!estaEliminadoEnStaff && emailLow) {
                            const snapAllStaff = await getDocs(collection(db, 'staff'));
                            for (const d of snapAllStaff.docs) {
                                const st = d.data();
                                const stEmail = String(st.email || '').toLowerCase().trim();
                                if (stEmail && stEmail === emailLow) {
                                    if (st.eliminado === true || st.estatus === 'Eliminado' || st.activo === false) {
                                        estaEliminadoEnStaff = true;
                                        break;
                                    }
                                }
                            }
                        }

                        if (estaEliminadoEnStaff) {
                            console.warn('[AUTH] Colaborador eliminado en staff detectado:', emailLow || user.uid);
                            // Auto-parchear documento de usuarios para que quede inactivo
                            try {
                                await fsUpdateDoc(fsDoc(db, 'usuarios', user.uid), {
                                    role: 'Inactivo',
                                    activo: false,
                                    bloqueado: true,
                                    eliminado: true,
                                    motivoBaja: 'Baja detectada por eliminacion en staff'
                                });
                            } catch (_) {}

                            sessionStorage.setItem('loginError', 'ACCESO DENEGADO: Tu cuenta de colaborador ha sido dada de baja por la administracion de Clinica ALFRA.');
                            await signOut(auth);
                            localStorage.clear();
                            setCurrentUser(null);
                            setUserRole(null);
                            setLoading(false);
                            return;
                        }
                    } catch (errStaff) {
                        console.warn('Error verificando estatus de staff en onAuthStateChanged:', errStaff);
                    }

                    const role = userData ? userData.role : null;
                    let debeCambiar = userData ? Boolean(userData.debeCambiarPassword) : false;

                    // Si no está marcado en usuarios, revisar en colección staff
                    if (!debeCambiar && (user.uid || emailLow)) {
                        try {
                            const { collection: fsC, query: fsQ, where: fsW, getDocs: fsG } = await import('firebase/firestore');
                            if (user.uid) {
                                const qS = fsQ(fsC(db, 'staff'), fsW('uid', '==', user.uid));
                                const sn = await fsG(qS);
                                for (const d of sn.docs) {
                                    if (d.data().debeCambiarPassword === true) {
                                        debeCambiar = true;
                                        break;
                                    }
                                }
                            }
                            if (!debeCambiar && emailLow) {
                                const qS = fsQ(fsC(db, 'staff'), fsW('email', '==', emailLow));
                                const sn = await fsG(qS);
                                for (const d of sn.docs) {
                                    if (d.data().debeCambiarPassword === true) {
                                        debeCambiar = true;
                                        break;
                                    }
                                }
                            }
                        } catch (_) {}
                    }

                    setDebeCambiarPassword(debeCambiar || false);
                    if (role && role !== 'Inactivo') {
                        setUserRole(role);
                        localStorage.removeItem('mockRole');
                        registerPushNotifications(user.uid);
                    } else {
                        // El usuario existe en Auth pero no en /usuarios -> tratar como Paciente
                        setUserRole('Paciente');
                        registerPushNotifications(user.uid);
                    }
                }
            } else {
                localStorage.removeItem('mockRole');
                setCurrentUser(null);
                setUserRole(null);
            }
            setLoading(false);
        });

        return () => unsubscribe();
    }, []);

    // ── Registro de Notificaciones Push (Móvil y Escritorio) ──────
    const registerPushNotifications = async (uid) => {
        // En PC / Navegador Web: solicitar permisos de notificaciones del sistema
        if (!Capacitor.isNativePlatform()) {
            if (typeof window !== 'undefined' && 'Notification' in window) {
                if (Notification.permission === 'default') {
                    try {
                        await Notification.requestPermission();
                    } catch (_) {}
                }
            }
            return;
        }

        try {
            // 1. Pedir permisos nativos
            let permStatus = await PushNotifications.checkPermissions();
            if (permStatus.receive !== 'granted') {
                permStatus = await PushNotifications.requestPermissions();
            }

            if (permStatus.receive !== 'granted') {
                console.warn('[NOTIF] Permisos de notificación no otorgados');
                return;
            }

            // 2. Crear canales de notificación para Android 8.0+ (Oreo a Android 16)
            if (Capacitor.getPlatform() === 'android') {
                try {
                    // Canal prioritario v2 con vibración forzada y sonido nativo
                    await PushNotifications.createChannel({
                        id: 'alfra_citas_urgentes_v2',
                        name: 'Citas y Alertas ALFRA (Vibración y Sonido)',
                        description: 'Notificaciones sobre citas médicas con vibración física y sonido',
                        importance: 5, // 5 = IMPORTANCE_HIGH (banner emergente, sonido y vibración)
                        visibility: 1, // 1 = Visible en pantalla de bloqueo
                        sound: 'default',
                        vibration: true,
                        lights: true,
                        lightColor: '#20B2AA'
                    });

                    // Canal secundario alfra_citas_alertas
                    await PushNotifications.createChannel({
                        id: 'alfra_citas_alertas',
                        name: 'Citas y Alertas ALFRA',
                        description: 'Notificaciones sobre citas médicas, recordatorios y avisos clínicos',
                        importance: 5, // 5 = IMPORTANCE_HIGH (banner emergente, sonido y vibración)
                        visibility: 1, // 1 = Visible en pantalla de bloqueo
                        sound: 'default',
                        vibration: true,
                        lights: true,
                        lightColor: '#20B2AA'
                    });

                    // Canal secundario fallback oficial de Firebase Cloud Messaging
                    await PushNotifications.createChannel({
                        id: 'fcm_fallback_notification_channel',
                        name: 'Notificaciones ALFRA',
                        description: 'Avisos y mensajes directos del sistema ALFRA',
                        importance: 5,
                        visibility: 1,
                        sound: 'default',
                        vibration: true,
                        lights: true,
                        lightColor: '#20B2AA'
                    });
                } catch (chErr) {
                    console.warn('[NOTIF] Aviso al crear canales de notificaciones:', chErr);
                }
            }

            // 3. Limpiar y registrar listeners ANTES de solicitar el registro nativo FCM
            try {
                await PushNotifications.removeAllListeners();
            } catch (_) {}

            // Helper para persistir token FCM de forma redundante y resiliente
            const guardarTokenFCM = async (tokenVal) => {
                if (!tokenVal || typeof tokenVal !== 'string' || tokenVal.length < 15) return;
                console.log('[NOTIF] Sincronizando token FCM en Firestore:', tokenVal.substring(0, 15) + '...');
                const tokenData = {
                    fcmToken: tokenVal,
                    fcmTokens: arrayUnion(tokenVal),
                    fcmTokenUpdatedAt: new Date().toISOString(),
                    dispositivo: Capacitor.getPlatform()
                };

                // Guardar en localStorage
                try { localStorage.setItem('fcmToken', tokenVal); } catch (_) {}

                // 1. Guardar en /usuarios/{uid}
                try {
                    await setDoc(doc(db, 'usuarios', uid), tokenData, { merge: true });
                } catch (e) {
                    console.warn('[NOTIF] Error guardando token en usuarios:', e);
                }

                // 2. Sincronizar en /staff (por doc ID, campo uid y email)
                try {
                    const staffRef = doc(db, 'staff', uid);
                    const staffDoc = await getDoc(staffRef);
                    if (staffDoc.exists()) {
                        await setDoc(staffRef, { fcmToken: tokenVal, fcmTokens: arrayUnion(tokenVal), fcmTokenUpdatedAt: tokenData.fcmTokenUpdatedAt, uid }, { merge: true });
                    }
                    const qStaff = query(collection(db, 'staff'), where('uid', '==', uid));
                    const snapStaff = await getDocs(qStaff);
                    snapStaff.forEach(async (d) => {
                        await setDoc(d.ref, { fcmToken: tokenVal, fcmTokens: arrayUnion(tokenVal), fcmTokenUpdatedAt: tokenData.fcmTokenUpdatedAt, uid }, { merge: true });
                    });

                    if (currentUser?.email) {
                        const emailLow = currentUser.email.toLowerCase().trim();
                        const qStaffEmail = query(collection(db, 'staff'), where('email', '==', emailLow));
                        const snapStaffEmail = await getDocs(qStaffEmail);
                        snapStaffEmail.forEach(async (d) => {
                            await setDoc(d.ref, { fcmToken: tokenVal, fcmTokens: arrayUnion(tokenVal), fcmTokenUpdatedAt: tokenData.fcmTokenUpdatedAt, uid }, { merge: true });
                        });
                    }
                } catch (eSt) {
                    console.warn('[NOTIF] Error sincronizando token en staff:', eSt);
                }

                // 3. Sincronizar en /pacientes
                try {
                    const qPac = query(collection(db, 'pacientes'), where('uid', '==', uid));
                    const pacSnap = await getDocs(qPac);
                    pacSnap.forEach(async (d) => {
                        await setDoc(d.ref, { fcmToken: tokenVal, fcmTokens: arrayUnion(tokenVal), fcmTokenUpdatedAt: tokenData.fcmTokenUpdatedAt }, { merge: true });
                    });
                } catch (_) {}
            };

            // Disparar sincronizacion INMEDIATA si ya existe un token en cache local
            try {
                const cachedToken = localStorage.getItem('fcmToken');
                if (cachedToken) {
                    await guardarTokenFCM(cachedToken);
                }
            } catch (_) {}

            // Listener: Token FCM recibido exitosamente
            PushNotifications.addListener('registration', async (token) => {
                console.log('[NOTIF] Push registration callback recibido:', token?.value?.substring(0, 15));
                if (token?.value) {
                    await guardarTokenFCM(token.value);
                }
            });

            PushNotifications.addListener('registrationError', (error) => {
                console.error('[NOTIF] Error en registro push:', error);
            });

            // 4. Registrar ante Firebase Cloud Messaging / APNs
            await PushNotifications.register();

            // 5. Notificación entrante (mientras la app está en primer plano)
            PushNotifications.addListener('pushNotificationReceived', (notification) => {
                console.log('[NOTIF] Push recibido en primer plano:', notification);
                try {
                    reproducirSonidoNotificacion();
                    if (typeof navigator !== 'undefined' && navigator.vibrate) {
                        navigator.vibrate([0, 500, 250, 500, 250, 500]);
                    }
                } catch (_) {}
            });

            // 6. Al tocar la notificación desde la barra de notificaciones del celular
            PushNotifications.addListener('pushNotificationActionPerformed', (action) => {
                console.log('[NOTIF] Acción de notificación tocada:', action);
                try {
                    const data = action.notification?.data || {};
                    if (data.url) {
                        window.location.hash = data.url;
                    } else if (data.citaId) {
                        window.location.hash = '/agenda';
                    }
                } catch (_) {}
            });

        } catch (error) {
            console.error('[NOTIF] Error configurando Push Notifications nativas:', error);
        }
    };

    // Escuchar en tiempo real si el admin revoca o da de baja la cuenta del colaborador
    useEffect(() => {
        if (!currentUser?.uid || currentUser.uid.startsWith('mock-') || currentUser.uid.startsWith('master-')) return;

        const masterAdmins = [
            'antonio880718@gmail.com',
            'alejandra291714@gmail.com',
            'aleja291714@gmail.com'
        ];
        if (currentUser.email && masterAdmins.includes(currentUser.email.toLowerCase().trim())) return;

        const unsubLiveUser = onSnapshot(doc(db, 'usuarios', currentUser.uid), async (docSnap) => {
            if (docSnap.exists()) {
                const u = docSnap.data();
                if (u.bloqueado === true || u.activo === false || u.eliminado === true || u.role === 'Inactivo') {
                    console.warn('[AUTH] Cuenta desactivada en tiempo real por el Administrador. Expulsando sesion...');
                    sessionStorage.setItem('loginError', 'ACCESO DENEGADO: Tu cuenta de colaborador ha sido dada de baja por la administracion de Clinica ALFRA.');
                    await signOut(auth);
                    localStorage.clear();
                    setCurrentUser(null);
                    setUserRole(null);
                    window.location.href = '/login';
                }
            }
        }, (err) => console.warn('Error escuchando estado de usuario:', err));

        return () => unsubLiveUser();
    }, [currentUser?.uid]);

    const selectRole = (role) => {
        setUserRole(role);
        localStorage.setItem('selectedRole', role);
    };

    // ── Login ─────────────────────────────────────────────────────────────
    const login = async (email, password) => {
        let rawInput = String(email || '').trim();
        let mailLow = rawInput.toLowerCase();
        const isNotEmail = !mailLow.includes('@');
        const hasLetters = /[a-zA-Z]/.test(mailLow);
        let cleanDigits = isNotEmail ? mailLow.replace(/\D/g, '') : '';
        let matchingPatientDoc = null;

        // A) Si ingresó un usuario corto con letras sin '@' (ej. wendy, esmeralda2, arodriguez, recepcion)
        if (isNotEmail && hasLetters) {
            try {
                const { collection: fsCol, getDocs: fsGet } = await import('firebase/firestore');
                const snapStaff = await fsGet(fsCol(db, 'staff'));
                let staffMatchEmail = null;
                for (const d of snapStaff.docs) {
                    const st = d.data();
                    if (st.eliminado === true || st.estatus === 'Eliminado' || st.activo === false) continue;
                    const stEmail = String(st.email || '').toLowerCase().trim();
                    const stPrefix = stEmail.split('@')[0];
                    const stNombre = String(st.nombre || '').toLowerCase().trim();
                    const stAlias = String(st.alias || '').toLowerCase().trim();
                    if (stPrefix === mailLow || stNombre === mailLow || stAlias === mailLow) {
                        staffMatchEmail = stEmail;
                        break;
                    }
                }
                if (staffMatchEmail) {
                    mailLow = staffMatchEmail;
                } else {
                    mailLow = `${mailLow}@alfra.com`;
                }
            } catch (_) {
                mailLow = `${mailLow}@alfra.com`;
            }
        }
        // B) Si ingresó un número de teléfono (solo dígitos / formato telefónico)
        else if (isNotEmail) {
            if (cleanDigits.length < 7) {
                throw new Error('Por favor ingresa un número de teléfono válido (a 10 dígitos) o tu correo electrónico.');
            }

            const { doc: fsDoc, getDoc: fsGetDoc, collection: fsCol, getDocs: fsGet } = await import('firebase/firestore');
            let emailResuelto = null;
            const last10 = cleanDigits.slice(-10);
            const candidates = Array.from(new Set([cleanDigits, last10, `52${last10}`, `1${last10}`])).filter(x => x.length >= 7);

            // 1. Consultar en 'directorio_pacientes' probando variantes de 10 y 11-12 dígitos
            for (const cand of candidates) {
                try {
                    const snapDir = await fsGetDoc(fsDoc(db, 'directorio_pacientes', cand));
                    if (snapDir.exists()) {
                        const dirData = snapDir.data();
                        matchingPatientDoc = { id: dirData.pacienteId, ...dirData };
                        const m = dirData.email;
                        if (m && String(m).includes('@')) {
                            emailResuelto = String(m).toLowerCase().trim();
                        }
                        break;
                    }
                } catch (errDir) {
                    console.warn('Error consultando directorio_pacientes:', errDir);
                }
            }

            // 2. Si no está en directorio_pacientes, revisar si es el teléfono de un colaborador activo en 'staff'
            let staffPhoneEmail = null;
            if (!matchingPatientDoc) {
                try {
                    const snapStaff = await fsGet(fsCol(db, 'staff'));
                    for (const d of snapStaff.docs) {
                        const st = d.data();
                        if (st.eliminado === true || st.estatus === 'Eliminado' || st.activo === false) continue;
                        const sTel = String(st.telefono || '').replace(/\D/g, '').slice(-10);
                        if (sTel && sTel === last10 && st.email) {
                            staffPhoneEmail = String(st.email).toLowerCase().trim();
                            break;
                        }
                    }
                } catch (_) {}
            }

            if (staffPhoneEmail) {
                mailLow = staffPhoneEmail;
            } else if (emailResuelto) {
                mailLow = emailResuelto;
            } else if (matchingPatientDoc) {
                mailLow = `${last10}@paciente.alfra.mx`;
            } else {
                throw new Error(`No encontramos ningún expediente asociado al teléfono "${last10}". Si eres paciente nuevo, puedes registrarte abajo.`);
            }

            if (!password) {
                if (matchingPatientDoc && matchingPatientDoc.tienePassword === false) {
                    const errAct = new Error('PACIENTE_REQUIERE_ACTIVACION');
                    errAct.code = 'PACIENTE_REQUIERE_ACTIVACION';
                    errAct.paciente = {
                        id: matchingPatientDoc.id || matchingPatientDoc.pacienteId,
                        nombre: matchingPatientDoc.nombre || '',
                        telefono: matchingPatientDoc.telefono || last10,
                        email: emailResuelto || matchingPatientDoc.email || ''
                    };
                    throw errAct;
                }
                throw new Error('Por favor ingresa tu contraseña para iniciar sesión.');
            }
        } else {
            if (!password) {
                throw new Error('Por favor ingresa tu contraseña para iniciar sesión.');
            }
        }

        const masterAdmins = [
            'antonio880718@gmail.com',
            'alejandra291714@gmail.com',
            'aleja291714@gmail.com',
            'arodriguez@alfra.com',
            'admin@alfra.com'
        ];

        try {
            const cred = await signInWithEmailAndPassword(auth, mailLow, password);
            const uid = cred.user.uid;
            localStorage.removeItem('mockRole');

            // Si inició sesión como paciente con teléfono, asegurar sincronización del directorio
            if (isNotEmail && !hasLetters && cleanDigits && matchingPatientDoc) {
                const last10 = cleanDigits.slice(-10);
                try {
                    const { doc: fsDoc, setDoc: fsSet, updateDoc: fsUp } = await import('firebase/firestore');
                    await fsSet(fsDoc(db, 'directorio_pacientes', last10), {
                        tienePassword: true,
                        uid,
                        email: mailLow,
                        pacienteId: matchingPatientDoc?.id || '',
                        updatedAt: new Date().toISOString()
                    }, { merge: true });

                    if (matchingPatientDoc.id) {
                        await fsSet(fsDoc(db, 'usuarios', uid), {
                            pacienteId: matchingPatientDoc.id,
                            telefono: last10 || matchingPatientDoc.telefono || '',
                            role: 'Paciente',
                            email: mailLow
                        }, { merge: true });
                        await fsUp(fsDoc(db, 'pacientes', matchingPatientDoc.id), {
                            uid,
                            updatedAt: new Date().toISOString()
                        }).catch(() => {});
                    }
                } catch (e) {
                    console.warn('Aviso vinculando paciente post-login:', e);
                }
            }

            const userData = await getUserData(uid);

            // Si es un admin maestro, asignar acceso directo
            if (masterAdmins.includes(mailLow)) {
                setCurrentUser(cred.user);
                setUserRole('Administrador');
                setDebeCambiarPassword(false);
                sincronizarBajasStaff().catch(() => {});
                return cred;
            }

            // VALIDACION ESTRICTA DE BAJA EN USUARIOS
            if (userData?.bloqueado === true || userData?.activo === false || userData?.eliminado === true || userData?.role === 'Inactivo') {
                sessionStorage.setItem('loginError', 'ACCESO DENEGADO: Tu cuenta de colaborador ha sido dada de baja por la administracion de Clinica ALFRA.');
                await signOut(auth);
                localStorage.clear();
                throw new Error('ACCESO DENEGADO: Tu cuenta de colaborador ha sido dada de baja por la administracion de Clinica ALFRA.');
            }

            // Validacion en coleccion staff (por UID y por email)
            let roleFromStaff = null;
            let debeCambiarFromStaff = false;
            try {
                const { collection: fsCol, getDocs: fsGet, doc: fsDoc, updateDoc: fsUpdateDoc, setDoc: fsSetDoc } = await import('firebase/firestore');
                let bajaDetectada = false;

                const snapAllStaff = await fsGet(fsCol(db, 'staff'));
                for (const d of snapAllStaff.docs) {
                    const st = d.data();
                    const stEmail = String(st.email || '').toLowerCase().trim();
                    if ((uid && st.uid === uid) || (mailLow && stEmail === mailLow)) {
                        if (st.eliminado === true || st.estatus === 'Eliminado' || st.activo === false) {
                            bajaDetectada = true;
                            break;
                        }
                        if (st.debeCambiarPassword === true) {
                            debeCambiarFromStaff = true;
                        }
                        const p = String(st.puesto || st.rol || st.role || '').toLowerCase();
                        if (p.includes('admin')) roleFromStaff = 'Administrador';
                        else if (p.includes('recep')) roleFromStaff = 'Recepcionista';
                        else if (p.includes('limpieza') || p.includes('intendencia') || p.includes('mantenimiento')) roleFromStaff = 'Limpieza';
                        else if (p.includes('doctor')) roleFromStaff = 'Doctor';
                        else roleFromStaff = 'Especialista';
                    }
                }

                if (bajaDetectada) {
                    try {
                        await fsUpdateDoc(fsDoc(db, 'usuarios', uid), {
                            role: 'Inactivo',
                            activo: false,
                            bloqueado: true,
                            eliminado: true,
                            motivoBaja: 'Baja detectada al intentar login'
                        });
                    } catch (_) {}

                    sessionStorage.setItem('loginError', 'ACCESO DENEGADO: Tu cuenta de colaborador ha sido dada de baja por la administracion de Clinica ALFRA.');
                    await signOut(auth);
                    localStorage.clear();
                    throw new Error('ACCESO DENEGADO: Tu cuenta de colaborador ha sido dada de baja por la administracion de Clinica ALFRA.');
                }

                // Auto-reparar documento en /usuarios si faltaba el rol de staff
                if (roleFromStaff && (!userData || !userData.role || userData.role === 'Paciente')) {
                    try {
                        await fsSetDoc(fsDoc(db, 'usuarios', uid), {
                            uid,
                            email: mailLow,
                            role: roleFromStaff,
                            activo: true,
                            bloqueado: false,
                            eliminado: false
                        }, { merge: true });
                    } catch (_) {}
                }
            } catch (errVerif) {
                if (errVerif.message && errVerif.message.includes('ACCESO DENEGADO')) {
                    throw errVerif;
                }
            }

            const role = (userData && userData.role && userData.role !== 'Paciente')
                ? userData.role
                : (roleFromStaff || (userData ? userData.role : 'Paciente'));
            const debeCambiar = Boolean(userData?.debeCambiarPassword || debeCambiarFromStaff);

            setDebeCambiarPassword(debeCambiar);
            setCurrentUser(cred.user);
            setUserRole(role || 'Paciente');

            if (Capacitor.isNativePlatform()) {
                registerPushNotifications(uid);
            }

            return cred;
        } catch (error) {
            if (matchingPatientDoc && matchingPatientDoc.tienePassword === false && (error.code === 'auth/user-not-found' || error.code === 'auth/invalid-credential')) {
                if (password && String(password).length >= 6) {
                    try {
                        const newCred = await createUserWithEmailAndPassword(auth, mailLow, password);
                        const newUid = newCred.user.uid;
                        const last10 = cleanDigits.slice(-10);
                        const pacId = matchingPatientDoc.id || matchingPatientDoc.pacienteId;
                        const { doc: fsDoc, setDoc: fsSet, updateDoc: fsUp } = await import('firebase/firestore');

                        await fsSet(fsDoc(db, 'usuarios', newUid), {
                            uid: newUid,
                            email: mailLow,
                            nombre: matchingPatientDoc.nombre || '',
                            telefono: last10 || matchingPatientDoc.telefono || '',
                            role: 'Paciente',
                            pacienteId: pacId || '',
                            activo: true,
                            bloqueado: false,
                            eliminado: false,
                            createdAt: new Date().toISOString()
                        }, { merge: true });

                        if (pacId) {
                            await fsUp(fsDoc(db, 'pacientes', pacId), {
                                uid: newUid,
                                email: mailLow,
                                updatedAt: new Date().toISOString()
                            }).catch(() => {});
                        }

                        if (last10) {
                            await fsSet(fsDoc(db, 'directorio_pacientes', last10), {
                                tienePassword: true,
                                uid: newUid,
                                email: mailLow,
                                pacienteId: pacId || '',
                                updatedAt: new Date().toISOString()
                            }, { merge: true });
                        }

                        setDebeCambiarPassword(false);
                        setCurrentUser(newCred.user);
                        setUserRole('Paciente');
                        if (Capacitor.isNativePlatform()) {
                            registerPushNotifications(newUid);
                        }
                        return newCred;
                    } catch (actErr) {
                        console.warn('Auto-activacion directa omitida:', actErr);
                    }
                }

                const errAct = new Error('PACIENTE_REQUIERE_ACTIVACION');
                errAct.code = 'PACIENTE_REQUIERE_ACTIVACION';
                errAct.paciente = {
                    id: matchingPatientDoc.id || matchingPatientDoc.pacienteId,
                    nombre: matchingPatientDoc.nombre || '',
                    telefono: matchingPatientDoc.telefono || cleanDigits.slice(-10),
                    email: mailLow
                };
                throw errAct;
            }
            console.error("Login error:", error);
            throw error;
        }
    };

    const registerPaciente = async ({ email, password, nombre, telefono, fechaNacimiento, comoNosConocio }) => {
        const cleanPhone = String(telefono || '').replace(/\D/g, '');
        
        // Si no se proporcionó correo, se genera uno seguro en base al teléfono
        const targetEmail = (email && String(email).includes('@'))
            ? String(email).toLowerCase().trim()
            : `${cleanPhone || 'paciente'}@paciente.alfra.mx`;

        // 1. Crear cuenta en Firebase Auth
        const cred = await createUserWithEmailAndPassword(auth, targetEmail, password);
        const uid = cred.user.uid;

        // 2. Crear documento en /usuarios con role=Paciente
        await setDoc(doc(db, 'usuarios', uid), {
            uid,
            email: targetEmail,
            nombre: nombre || '',
            telefono: telefono || '',
            role: 'Paciente',
            createdAt: new Date().toISOString(),
        });

        // 3. Buscar si el paciente ya existe en 'pacientes' por directorio, teléfono, correo o nombre para unificar (Merge)
        const { addDoc, collection, getDocs, getDoc, updateDoc, doc: firestoreDoc } = await import('firebase/firestore');
        let existingPatientRef = null;
        let matchedPatientId = null;

        const normalizarNombre = (txt = '') =>
            String(txt || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/\s+/g, ' ').trim();

        const inputNombreNorm = normalizarNombre(nombre);
        const last10Input = cleanPhone.slice(-10);

        try {
            // A) Primer intento prioritario: Buscar en directorio_pacientes por los últimos 10 dígitos
            if (last10Input && last10Input.length === 10) {
                try {
                    const dirSnap = await getDoc(firestoreDoc(db, 'directorio_pacientes', last10Input));
                    if (dirSnap.exists() && dirSnap.data().pacienteId) {
                        const targetId = dirSnap.data().pacienteId;
                        const pacDocSnap = await getDoc(firestoreDoc(db, 'pacientes', targetId));
                        if (pacDocSnap.exists()) {
                            existingPatientRef = firestoreDoc(db, 'pacientes', targetId);
                            matchedPatientId = targetId;
                        }
                    }
                } catch (_) {}
            }

            // B) Segundo intento: Recorrer pacientes con coincidencias robustas de teléfono, correo o nombre completo
            if (!matchedPatientId) {
                const snapAll = await getDocs(collection(db, 'pacientes'));
                for (const d of snapAll.docs) {
                    const data = d.data();
                    const pTel = String(data.telefono || data.celular || '').replace(/\D/g, '');
                    const last10PTel = pTel.slice(-10);
                    const pEmail = String(data.email || data.correo || '').toLowerCase().trim();
                    const pNombreNorm = normalizarNombre(data.nombre);

                    const matchTel = last10Input && last10PTel && (last10PTel === last10Input);
                    const matchEmail = targetEmail && pEmail && (pEmail === targetEmail || (data.emailPrincipal && data.emailPrincipal.toLowerCase().trim() === targetEmail));
                    const matchNombre = inputNombreNorm && pNombreNorm && (pNombreNorm === inputNombreNorm);

                    if (matchTel || matchEmail || matchNombre) {
                        existingPatientRef = firestoreDoc(db, 'pacientes', d.id);
                        matchedPatientId = d.id;
                        break;
                    }
                }
            }
        } catch (errSearch) {
            console.warn('Busqueda merge paciente omitida:', errSearch);
        }

        if (existingPatientRef) {
            // Unificar cuenta: Actualizar el UID y correo sin borrar historial de citas o tratamientos
            await updateDoc(existingPatientRef, {
                uid,
                email: targetEmail,
                ...(nombre ? { nombre } : {}),
                ...(telefono ? { telefono } : {}),
                ...(fechaNacimiento ? { fechaNacimiento } : {}),
                ...(comoNosConocio ? { comoNosConocio } : {}),
                updatedAt: new Date().toISOString()
            });
            if (matchedPatientId) {
                try {
                    await setDoc(doc(db, 'usuarios', uid), { pacienteId: matchedPatientId }, { merge: true });
                } catch(e) {}
            }
        } else {
            // Crear nuevo perfil si no hay expediente previo en clínica
            const newDoc = await addDoc(collection(db, 'pacientes'), {
                uid,
                nombre: nombre || '',
                email: targetEmail,
                telefono: telefono || '',
                fechaNacimiento: fechaNacimiento || '',
                comoNosConocio: comoNosConocio || '',
                tipoTratamiento: 'Mixto',
                especialistaAsignado: '',
                especialistaAsignadoNombre: '',
                estado: 'Activo',
                sellosLealtad: 0,
                recompensasDisponibles: 0,
                createdAt: new Date().toISOString(),
            });
            matchedPatientId = newDoc.id;
            try {
                await setDoc(doc(db, 'usuarios', uid), { pacienteId: newDoc.id }, { merge: true });
            } catch(e) {}
        }

        // 4. Actualizar directorio_pacientes con estado tienePassword: true
        if (cleanPhone && cleanPhone.length >= 7) {
            try {
                await setDoc(firestoreDoc(db, 'directorio_pacientes', cleanPhone), {
                    telefono: cleanPhone,
                    nombre: nombre || '',
                    email: targetEmail,
                    pacienteId: matchedPatientId,
                    tienePassword: true,
                    uid,
                    updatedAt: new Date().toISOString()
                }, { merge: true });
            } catch(errDir) {
                console.warn('Error actualizando directorio_pacientes en registro:', errDir);
            }
        }

        // onAuthStateChanged manejará el estado del usuario
        return cred.user;
    };

    const logout = async () => {
        localStorage.removeItem('mockRole');
        setCurrentUser(null);
        setUserRole(null);
        try { await signOut(auth); } catch { /* ignore */ }
    };

    // ── Reset Password (con soporte a teléfono) ──────────────────────────────────
    const resetPassword = async (emailOrPhone) => {
        let target = String(emailOrPhone || '').trim();
        if (!target.includes('@')) {
            const clean = target.replace(/\D/g, '');
            const { collection: fsCol, getDocs: fsGet } = await import('firebase/firestore');
            let resuelto = null;
            try {
                const snapP = await fsGet(fsCol(db, 'pacientes'));
                for (const d of snapP.docs) {
                    const data = d.data();
                    const pTel = String(data.telefono || data.celular || '').replace(/\D/g, '');
                    if (pTel && (pTel === clean || pTel.endsWith(clean) || clean.endsWith(pTel))) {
                        const m = data.email || data.correo;
                        if (m && String(m).includes('@')) {
                            resuelto = String(m).toLowerCase().trim();
                            break;
                        }
                    }
                }
            } catch (_) {}

            if (!resuelto) {
                try {
                    const snapU = await fsGet(fsCol(db, 'usuarios'));
                    for (const d of snapU.docs) {
                        const data = d.data();
                        const uTel = String(data.telefono || data.celular || '').replace(/\D/g, '');
                        if (uTel && (uTel === clean || uTel.endsWith(clean) || clean.endsWith(uTel))) {
                            const m = data.email || data.correo;
                            if (m && String(m).includes('@')) {
                                resuelto = String(m).toLowerCase().trim();
                                break;
                            }
                        }
                    }
                } catch (_) {}
            }
            if (!resuelto) {
                throw new Error(`No encontramos ningún correo vinculado al teléfono "${clean}".`);
            }
            target = resuelto;
        }
        return sendPasswordResetEmail(auth, target);
    };

    return (
        <AuthContext.Provider value={{ currentUser, userRole, loading, login, logout, registerPaciente, resetPassword, selectRole, debeCambiarPassword, setDebeCambiarPassword }}>
            {!loading && children}
        </AuthContext.Provider>
    );
}

export function useAuth() {
    return useContext(AuthContext);
}
