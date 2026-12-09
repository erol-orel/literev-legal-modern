import { defineMessages } from "@/i18n/catalog";

/** The signed-out pages: sign-in, sign-up, password reset, e-mail confirmation. */
export const authMessages = defineMessages({
  // Brand panel
  brandHeadline: {
    fr: "La jurisprudence suisse, les lois et les arrêts de la CourEDH, recherchés et cités.",
    de: "Schweizer Rechtsprechung, Gesetze und Urteile des EGMR, recherchiert und belegt.",
    it: "Giurisprudenza svizzera, leggi e sentenze della CorteEDU, ricercate e citate.",
    en: "Swiss case law, statutes and ECtHR judgments, researched and cited.",
  },
  brandBody: {
    fr: "Chaque référence, extrait et chiffre d’un mémo de recherche est contrôlé dans sa source.",
    de: "Jeder Verweis, jedes Zitat und jede Zahl eines Recherche-Memos wird an der Quelle geprüft.",
    it: "Ogni riferimento, estratto e cifra di un memo di ricerca è verificato nella sua fonte.",
    en: "Every citation, quote and figure in a research memo is checked against its source.",
  },
  brandFooter: {
    fr: "LiteRev Legal · Recherche juridique en droit suisse",
    de: "LiteRev Legal · Rechtsrecherche im Schweizer Recht",
    it: "LiteRev Legal · Ricerca giuridica nel diritto svizzero",
    en: "LiteRev Legal · Legal research for Swiss law",
  },

  // Shared
  email: { fr: "E-mail", de: "E-Mail", it: "E-mail", en: "E-mail" },
  username: { fr: "Nom d’utilisateur", de: "Benutzername", it: "Nome utente", en: "Username" },
  password: { fr: "Mot de passe", de: "Passwort", it: "Password", en: "Password" },
  showPassword: {
    fr: "Afficher le mot de passe",
    de: "Passwort anzeigen",
    it: "Mostra la password",
    en: "Show password",
  },
  hidePassword: {
    fr: "Masquer le mot de passe",
    de: "Passwort verbergen",
    it: "Nascondi la password",
    en: "Hide password",
  },
  passwordHint: {
    fr: "Au moins 8 caractères, pas uniquement des chiffres, pas un mot de passe courant.",
    de: "Mindestens 8 Zeichen, nicht nur Ziffern, kein gängiges Passwort.",
    it: "Almeno 8 caratteri, non solo cifre, non una password comune.",
    en: "At least 8 characters, not only digits, not a common password.",
  },
  passwordsDiffer: {
    fr: "Les deux mots de passe ne correspondent pas.",
    de: "Die beiden Passwörter stimmen nicht überein.",
    it: "Le due password non corrispondono.",
    en: "The two passwords differ.",
  },
  signIn: { fr: "Se connecter", de: "Anmelden", it: "Accedi", en: "Sign in" },
  backToSignIn: {
    fr: "Retour à la connexion",
    de: "Zurück zur Anmeldung",
    it: "Torna all’accesso",
    en: "Back to sign in",
  },
  goToSignIn: {
    fr: "Aller à la connexion",
    de: "Zur Anmeldung",
    it: "Vai all’accesso",
    en: "Go to sign in",
  },
  checkingLink: {
    fr: "Vérification du lien…",
    de: "Link wird geprüft…",
    it: "Verifica del link…",
    en: "Checking the link…",
  },
  linkExpired: {
    fr: "Ce lien a expiré",
    de: "Dieser Link ist abgelaufen",
    it: "Questo link è scaduto",
    en: "This link has expired",
  },
  confirmEmailTitle: {
    fr: "Confirmez votre adresse e-mail",
    de: "Bestätigen Sie Ihre E-Mail-Adresse",
    it: "Confermate il vostro indirizzo e-mail",
    en: "Confirm your e-mail address",
  },

  // Errors of the account API
  offline: {
    fr: "Le serveur est injoignable. Vérifiez votre connexion, puis réessayez.",
    de: "Der Server ist nicht erreichbar. Prüfen Sie Ihre Verbindung und versuchen Sie es erneut.",
    it: "Il server non è raggiungibile. Verificate la connessione, poi riprovate.",
    en: "Could not reach the server. Check your connection, then try again.",
  },
  genericError: {
    fr: "Une erreur s’est produite. Réessayez.",
    de: "Es ist ein Fehler aufgetreten. Versuchen Sie es erneut.",
    it: "Si è verificato un errore. Riprovate.",
    en: "Something went wrong. Try again.",
  },
  tooManyAttempts: {
    fr: "Trop de tentatives. Patientez quelques minutes, puis réessayez.",
    de: "Zu viele Versuche. Warten Sie einige Minuten und versuchen Sie es dann erneut.",
    it: "Troppi tentativi. Attendete qualche minuto, poi riprovate.",
    en: "Too many attempts. Wait a few minutes, then try again.",
  },
  pageExpired: {
    fr: "Cette page a expiré. Rechargez-la, puis réessayez.",
    de: "Diese Seite ist abgelaufen. Laden Sie sie neu und versuchen Sie es dann erneut.",
    it: "Questa pagina è scaduta. Ricaricatela, poi riprovate.",
    en: "This page has expired. Reload it, then try again.",
  },

  // Sign-in
  signInTitle: {
    fr: "Connexion à LiteRev Legal",
    de: "Bei LiteRev Legal anmelden",
    it: "Accedi a LiteRev Legal",
    en: "Sign in to LiteRev Legal",
  },
  newHere: {
    fr: "Nouveau sur LiteRev Legal ?",
    de: "Neu bei LiteRev Legal?",
    it: "Nuovi su LiteRev Legal?",
    en: "New to LiteRev Legal?",
  },
  createAnAccount: { fr: "Créer un compte", de: "Konto erstellen", it: "Crea un account", en: "Create an account" },
  emailOrUsername: {
    fr: "E-mail ou nom d’utilisateur",
    de: "E-Mail oder Benutzername",
    it: "E-mail o nome utente",
    en: "E-mail or username",
  },
  forgotPassword: {
    fr: "Mot de passe oublié ?",
    de: "Passwort vergessen?",
    it: "Password dimenticata?",
    en: "Forgot password?",
  },
  verifyEmailDescription: {
    fr: "L’adresse e-mail de ce compte n’est pas encore confirmée. Nous lui avons envoyé un lien de confirmation : ouvrez-le, puis connectez-vous.",
    de: "Die E-Mail-Adresse dieses Kontos ist noch nicht bestätigt. Wir haben ihr einen Bestätigungslink gesandt: Öffnen Sie ihn und melden Sie sich dann an.",
    it: "L’indirizzo e-mail di questo account non è ancora confermato. Vi abbiamo inviato un link di conferma: apritelo, poi accedete.",
    en: "This account's e-mail address is not confirmed yet. We have sent it a confirmation link: open it, then sign in.",
  },
  twoFactorTitle: {
    fr: "Authentification à deux facteurs",
    de: "Zwei-Faktor-Authentifizierung",
    it: "Autenticazione a due fattori",
    en: "Two-factor authentication",
  },
  twoFactorDescription: {
    fr: "Saisissez le code à 6 chiffres de votre application d’authentification, ou l’un de vos codes de récupération.",
    de: "Geben Sie den 6-stelligen Code Ihrer Authenticator-App oder einen Ihrer Wiederherstellungscodes ein.",
    it: "Inserite il codice a 6 cifre della vostra app di autenticazione, o uno dei vostri codici di recupero.",
    en: "Enter the 6-digit code from your authenticator app, or one of your recovery codes.",
  },
  authenticationCode: {
    fr: "Code d’authentification",
    de: "Authentifizierungscode",
    it: "Codice di autenticazione",
    en: "Authentication code",
  },
  verifyAndSignIn: {
    fr: "Vérifier et se connecter",
    de: "Prüfen und anmelden",
    it: "Verifica e accedi",
    en: "Verify and sign in",
  },
  useAnotherAccount: {
    fr: "Utiliser un autre compte",
    de: "Anderes Konto verwenden",
    it: "Usa un altro account",
    en: "Use another account",
  },

  // Sign-up
  signupClosedTitle: {
    fr: "Les inscriptions sont fermées",
    de: "Die Registrierung ist geschlossen",
    it: "Le registrazioni sono chiuse",
    en: "Sign-up is closed",
  },
  signupClosedDescription: {
    fr: "Un nouveau compte nécessite un code d’inscription fourni par votre administrateur, et aucun n’est disponible pour le moment. Demandez un accès à votre administrateur.",
    de: "Für ein neues Konto braucht es einen Registrierungscode Ihres Administrators, und derzeit ist keiner verfügbar. Bitten Sie Ihren Administrator um Zugang.",
    it: "Un nuovo account richiede un codice di registrazione fornito dal vostro amministratore, e al momento non ne è disponibile nessuno. Chiedete l’accesso al vostro amministratore.",
    en: "New accounts need a sign-up code from your administrator, and none is available at the moment. Ask your administrator for access.",
  },
  accountCreatedConfirm: {
    fr: "Votre compte est créé. Nous avons envoyé un lien de confirmation à {email} : ouvrez-le, puis connectez-vous.",
    de: "Ihr Konto ist erstellt. Wir haben einen Bestätigungslink an {email} gesandt: Öffnen Sie ihn und melden Sie sich dann an.",
    it: "Il vostro account è stato creato. Abbiamo inviato un link di conferma a {email}: apritelo, poi accedete.",
    en: "Your account is created. We have sent a confirmation link to {email}: open it, then sign in.",
  },
  signupTitle: { fr: "Créer un compte", de: "Konto erstellen", it: "Crea un account", en: "Create an account" },
  alreadyHaveAccount: {
    fr: "Vous avez déjà un compte ?",
    de: "Sie haben bereits ein Konto?",
    it: "Avete già un account?",
    en: "Already have an account?",
  },
  passwordAgain: {
    fr: "Mot de passe (confirmation)",
    de: "Passwort (Wiederholung)",
    it: "Password (conferma)",
    en: "Password (again)",
  },
  signupCode: { fr: "Code d’inscription", de: "Registrierungscode", it: "Codice di registrazione", en: "Sign-up code" },
  signupCodeHint: {
    fr: "Le code que votre administrateur vous a remis.",
    de: "Der Code, den Ihnen Ihr Administrator gegeben hat.",
    it: "Il codice che vi ha fornito il vostro amministratore.",
    en: "The code your administrator gave you.",
  },
  createAccount: { fr: "Créer le compte", de: "Konto erstellen", it: "Crea l’account", en: "Create account" },

  // Password reset
  checkEmailTitle: {
    fr: "Consultez vos e-mails",
    de: "Prüfen Sie Ihre E-Mails",
    it: "Controllate la vostra e-mail",
    en: "Check your e-mail",
  },
  resetSent: {
    fr: "Si {email} correspond à un compte, nous lui avons envoyé un lien pour choisir un nouveau mot de passe. S’il n’arrive pas d’ici quelques minutes, vérifiez vos courriers indésirables.",
    de: "Gehört {email} zu einem Konto, haben wir dorthin einen Link zum Festlegen eines neuen Passworts gesandt. Trifft er nicht innert einiger Minuten ein, prüfen Sie Ihren Spam-Ordner.",
    it: "Se {email} corrisponde a un account, vi abbiamo inviato un link per scegliere una nuova password. Se non arriva entro qualche minuto, controllate la cartella della posta indesiderata.",
    en: "If {email} belongs to an account, we have sent it a link to choose a new password. If it does not arrive within a few minutes, check your spam folder.",
  },
  resetTitle: {
    fr: "Réinitialiser votre mot de passe",
    de: "Passwort zurücksetzen",
    it: "Reimpostate la password",
    en: "Reset your password",
  },
  resetDescription: {
    fr: "Saisissez l’adresse e-mail de votre compte : nous vous enverrons un lien pour choisir un nouveau mot de passe.",
    de: "Geben Sie die E-Mail-Adresse Ihres Kontos ein: Wir senden Ihnen einen Link zum Festlegen eines neuen Passworts.",
    it: "Inserite l’indirizzo e-mail del vostro account: vi invieremo un link per scegliere una nuova password.",
    en: "Enter the e-mail address of your account and we will send you a link to choose a new password.",
  },
  sendResetLink: {
    fr: "Envoyer le lien",
    de: "Link senden",
    it: "Invia il link",
    en: "Send reset link",
  },
  passwordChangedTitle: {
    fr: "Votre mot de passe a été modifié",
    de: "Ihr Passwort wurde geändert",
    it: "La vostra password è stata modificata",
    en: "Your password has changed",
  },
  passwordChangedDescription: {
    fr: "Connectez-vous avec votre nouveau mot de passe.",
    de: "Melden Sie sich mit Ihrem neuen Passwort an.",
    it: "Accedete con la nuova password.",
    en: "Sign in with your new password.",
  },
  chooseNewPassword: {
    fr: "Choisir un nouveau mot de passe",
    de: "Neues Passwort festlegen",
    it: "Scegliete una nuova password",
    en: "Choose a new password",
  },
  resetLinkInvalid: {
    fr: "Le lien de réinitialisation est invalide ou a déjà été utilisé. Demandez-en un nouveau.",
    de: "Der Link zum Zurücksetzen ist ungültig oder wurde bereits verwendet. Fordern Sie einen neuen an.",
    it: "Il link di reimpostazione non è valido o è già stato usato. Chiedetene uno nuovo.",
    en: "The password reset link is invalid or has already been used. Ask for a new one.",
  },
  sendNewLink: {
    fr: "Envoyer un nouveau lien",
    de: "Neuen Link senden",
    it: "Invia un nuovo link",
    en: "Send a new link",
  },
  forAccount: {
    fr: "Pour le compte {account}.",
    de: "Für das Konto {account}.",
    it: "Per l’account {account}.",
    en: "For the account {account}.",
  },
  newPassword: { fr: "Nouveau mot de passe", de: "Neues Passwort", it: "Nuova password", en: "New password" },
  newPasswordAgain: {
    fr: "Nouveau mot de passe (confirmation)",
    de: "Neues Passwort (Wiederholung)",
    it: "Nuova password (conferma)",
    en: "New password (again)",
  },
  changePassword: {
    fr: "Changer le mot de passe",
    de: "Passwort ändern",
    it: "Cambia la password",
    en: "Change password",
  },

  // E-mail confirmation
  goToAccount: {
    fr: "Aller à votre compte",
    de: "Zu Ihrem Konto",
    it: "Vai al vostro account",
    en: "Go to your account",
  },
  emailConfirmedTitle: {
    fr: "Adresse e-mail confirmée",
    de: "E-Mail-Adresse bestätigt",
    it: "Indirizzo e-mail confermato",
    en: "E-mail address confirmed",
  },
  emailIsConfirmed: {
    fr: "{email} est confirmée.",
    de: "{email} ist bestätigt.",
    it: "{email} è confermato.",
    en: "{email} is confirmed.",
  },
  confirmLinkInvalidSignedIn: {
    fr: "Le lien de confirmation est invalide, a expiré ou a déjà été utilisé. Envoyez-en un nouveau depuis la page de votre compte.",
    de: "Der Bestätigungslink ist ungültig, abgelaufen oder wurde bereits verwendet. Senden Sie auf Ihrer Kontoseite einen neuen.",
    it: "Il link di conferma non è valido, è scaduto o è già stato usato. Inviatene uno nuovo dalla pagina del vostro account.",
    en: "The confirmation link is invalid, has expired or has already been used. Send a new one from your account page.",
  },
  confirmLinkInvalidSignedOut: {
    fr: "Le lien de confirmation est invalide, a expiré ou a déjà été utilisé. Connectez-vous, puis envoyez-en un nouveau depuis la page de votre compte.",
    de: "Der Bestätigungslink ist ungültig, abgelaufen oder wurde bereits verwendet. Melden Sie sich an und senden Sie dann auf Ihrer Kontoseite einen neuen.",
    it: "Il link di conferma non è valido, è scaduto o è già stato usato. Accedete, poi inviatene uno nuovo dalla pagina del vostro account.",
    en: "The confirmation link is invalid, has expired or has already been used. Sign in, then send a new one from your account page.",
  },
  confirmThatEmail: {
    fr: "Confirmez que {email} est votre adresse e-mail.",
    de: "Bestätigen Sie, dass {email} Ihre E-Mail-Adresse ist.",
    it: "Confermate che {email} è il vostro indirizzo e-mail.",
    en: "Confirm that {email} is your e-mail address.",
  },
});
