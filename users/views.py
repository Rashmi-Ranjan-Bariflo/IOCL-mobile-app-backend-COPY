import random

from datetime import timedelta

from django.core.mail import send_mail
from django.utils import timezone

from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.permissions import AllowAny, IsAuthenticated

from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken

from .authentication import CustomJWTAuthentication
from .models import User
from .serializers import UserSerializer
from django.conf import settings


# ==========================================================
#                      SIGN UP
# ==========================================================
class SignupView(APIView):

    permission_classes = [AllowAny]

    def post(self, request):

        email = request.data.get("email")
        phone = request.data.get("phone")
        password = request.data.get("password")
        confirm_password = request.data.get("confirm_password")

        # --------------------------------------------------
        # Validate required fields
        # --------------------------------------------------
        if not email or not password or not confirm_password:
            return Response(
                {
                    "success": False,
                    "message": (
                        "Email, password and confirm password " "are required."
                    ),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        email = str(email).strip().lower()

        # --------------------------------------------------
        # Check password confirmation
        # --------------------------------------------------
        if password != confirm_password:
            return Response(
                {
                    "success": False,
                    "message": ("Password and confirm password " "do not match."),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # --------------------------------------------------
        # Password length
        # --------------------------------------------------
        if len(password) < 6:
            return Response(
                {
                    "success": False,
                    "message": ("Password must be at least 6 characters."),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # --------------------------------------------------
        # Check email already exists
        # --------------------------------------------------
        if User.objects.filter(email__iexact=email).exists():
            return Response(
                {
                    "success": False,
                    "message": "Email is already registered.",
                },
                status=status.HTTP_409_CONFLICT,
            )

        # --------------------------------------------------
        # Validate phone
        # --------------------------------------------------
        if phone:

            phone = str(phone).strip()

            if not phone.isdigit():
                return Response(
                    {
                        "success": False,
                        "message": ("Phone number must contain " "only digits."),
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if len(phone) < 10 or len(phone) > 15:
                return Response(
                    {
                        "success": False,
                        "message": (
                            "Phone number must be between " "10 and 15 digits."
                        ),
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

        # --------------------------------------------------
        # Create user
        # --------------------------------------------------
        user = User(
            email=email,
            phone=phone,
            is_active=True,
        )

        user.set_password(password)
        user.save()

        # --------------------------------------------------
        # Generate JWT
        # --------------------------------------------------
        refresh = RefreshToken.for_user(user)

        return Response(
            {
                "success": True,
                "message": "Account created successfully.",
                "data": UserSerializer(user).data,
                "tokens": {
                    "access": str(refresh.access_token),
                    "refresh": str(refresh),
                },
            },
            status=status.HTTP_201_CREATED,
        )


# ==========================================================
#                      SIGN IN / LOGIN
# ==========================================================
class LoginView(APIView):

    permission_classes = [AllowAny]

    def post(self, request):

        email = request.data.get("email")
        password = request.data.get("password")

        # --------------------------------------------------
        # Validate input
        # --------------------------------------------------
        if email is None or password is None:
            return Response(
                {
                    "success": False,
                    "message": ("Email and password are required."),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        email = str(email).strip().lower()
        password = str(password)

        # --------------------------------------------------
        # Find user
        # --------------------------------------------------
        try:
            user = User.objects.get(email__iexact=email)

        except User.DoesNotExist:

            return Response(
                {
                    "success": False,
                    "message": "Invalid email or password.",
                },
                status=status.HTTP_401_UNAUTHORIZED,
            )

        # --------------------------------------------------
        # Check active
        # --------------------------------------------------
        if not user.is_active:

            return Response(
                {
                    "success": False,
                    "message": "User account is inactive.",
                },
                status=status.HTTP_403_FORBIDDEN,
            )

        # --------------------------------------------------
        # Check password
        # --------------------------------------------------
        if not user.check_password(password):

            return Response(
                {
                    "success": False,
                    "message": "Invalid email or password.",
                },
                status=status.HTTP_401_UNAUTHORIZED,
            )

        # --------------------------------------------------
        # Generate JWT
        # --------------------------------------------------
        refresh = RefreshToken.for_user(user)

        return Response(
            {
                "success": True,
                "message": "Login successful.",
                "data": UserSerializer(user).data,
                "tokens": {
                    "access": str(refresh.access_token),
                    "refresh": str(refresh),
                },
            },
            status=status.HTTP_200_OK,
        )


# ==========================================================
#                      USER LOGOUT
# ==========================================================
class LogoutView(APIView):

    authentication_classes = [CustomJWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):

        refresh_token = request.data.get("refresh")

        if not refresh_token:

            return Response(
                {
                    "success": False,
                    "message": "Refresh token is required.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:

            token = RefreshToken(refresh_token)

        except TokenError:

            return Response(
                {
                    "success": False,
                    "message": ("Invalid or expired refresh token."),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response(
            {
                "success": True,
                "message": "Logout successful.",
            },
            status=status.HTTP_200_OK,
        )


# ==========================================================
#                  FORGOT PASSWORD & SEND OTP
# ==========================================================


class SendOtp(APIView):

    permission_classes = [AllowAny]

    def post(self, request):

        email = request.data.get("email")

        if not email:
            return Response(
                {
                    "success": False,
                    "message": "Email is required.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        email = str(email).strip().lower()

        try:
            user = User.objects.get(email__iexact=email)

        except User.DoesNotExist:
            return Response(
                {
                    "success": True,
                    "message": "If the email is registered, an OTP has been sent.",
                },
                status=status.HTTP_200_OK,
            )

        if not user.is_active:
            return Response(
                {
                    "success": False,
                    "message": "User account is inactive.",
                },
                status=status.HTTP_403_FORBIDDEN,
            )

        otp = str(random.randint(100000, 999999))

        user.reset_otp = otp
        user.reset_otp_created_at = timezone.now()

        user.save(
            update_fields=[
                "reset_otp",
                "reset_otp_created_at",
                "updated_at",
            ]
        )

        subject = "Password Reset OTP - IOCL Water Treatment System"

        plain_message = (
            f"Hello,\n\n"
            f"Your password reset verification code is: {otp}\n\n"
            f"This verification code is valid for 10 minutes.\n\n"
            f"If you did not request this, please secure your account.\n\n"
            f"Regards,\n"
            f"Bariflo Labs Technical Team"
        )

        html_message = f"""
        <!DOCTYPE html>
        <html>
        <head>
            <meta charset="UTF-8">
            <meta name="viewport" content="width=device-width, initial-scale=1.0">

            <style>
                @keyframes pulse {{
                    0% {{ transform: scale(1); }}
                    50% {{ transform: scale(1.05); }}
                    100% {{ transform: scale(1); }}
                }}

                @keyframes fadeIn {{
                    from {{
                        opacity: 0;
                        transform: translateY(-15px);
                    }}
                    to {{
                        opacity: 1;
                        transform: translateY(0);
                    }}
                }}

                @keyframes glow {{
                    0% {{ box-shadow: 0 0 5px #60a5fa; }}
                    50% {{ box-shadow: 0 0 18px #60a5fa; }}
                    100% {{ box-shadow: 0 0 5px #60a5fa; }}
                }}

                .email-container {{
                    animation: fadeIn 0.8s ease-in-out;
                }}

                .otp-box {{
                    animation: pulse 2s infinite;
                }}

                .otp-code {{
                    animation: glow 2s infinite;
                }}

                @media only screen and (max-width: 600px) {{
                    .email-container {{
                        width: 100% !important;
                        padding: 20px !important;
                    }}

                    .otp-code {{
                        font-size: 29px !important;
                        letter-spacing: 6px !important;
                    }}
                }}
            </style>
        </head>

        <body style="
            margin: 0;
            padding: 0;
            background-color: #eef2f7;
            font-family: Arial, Helvetica, sans-serif;
        ">

            <table width="100%" cellpadding="0" cellspacing="0"
                border="0" style="background-color:#eef2f7; padding:35px 10px;">

                <tr>
                    <td align="center">

                        <table class="email-container"
                            width="560"
                            cellpadding="0"
                            cellspacing="0"
                            border="0"
                            style="
                                max-width:560px;
                                width:100%;
                                background:#ffffff;
                                border-radius:14px;
                                overflow:hidden;
                                box-shadow:0 8px 30px rgba(0,0,0,0.10);
                            ">

                            <!-- HEADER -->
                            <tr>
                                <td align="center"
                                    style="
                                        padding:38px 25px;
                                        background-color:#123b70;
                                        background-image:linear-gradient(135deg,#123b70,#0878c9);
                                        color:#ffffff;
                                    ">

                                    <div style="
                                        font-size:12px;
                                        letter-spacing:3px;
                                        font-weight:bold;
                                        color:#bfdbfe;
                                        margin-bottom:12px;
                                    ">
                                        BARIFLO LABS
                                    </div>

                                    <h1 style="
                                        margin:0;
                                        font-size:25px;
                                        color:#ffffff;
                                        font-weight:700;
                                    ">
                                        IOCL Water Treatment System
                                    </h1>

                                    <p style="
                                        margin:12px 0 0;
                                        font-size:14px;
                                        color:#dbeafe;
                                    ">
                                        Secure Account Verification
                                    </p>

                                </td>
                            </tr>

                            <!-- BODY -->
                            <tr>
                                <td style="padding:35px 30px 20px;">

                                    <p style="
                                        margin:0 0 15px;
                                        font-size:17px;
                                        color:#1e293b;
                                        font-weight:bold;
                                    ">
                                        Hello,
                                    </p>

                                    <p style="
                                        font-size:14px;
                                        line-height:1.8;
                                        color:#64748b;
                                    ">
                                        You have requested to reset your account
                                        password. Use the verification code below
                                        to continue resetting your password.
                                    </p>

                                    <!-- OTP SECTION -->
                                    <div style="
                                        margin:30px 0;
                                        padding:25px 15px;
                                        text-align:center;
                                        background-color:#eff6ff;
                                        border:1px solid #bfdbfe;
                                        border-radius:12px;
                                    ">

                                        <p style="
                                            margin:0 0 18px;
                                            font-size:12px;
                                            font-weight:bold;
                                            letter-spacing:2px;
                                            color:#2563eb;
                                            text-transform:uppercase;
                                        ">
                                            Your Verification Code
                                        </p>

                                        <div class="otp-box" style="
                                            display:inline-block;
                                            padding:17px 22px;
                                            background-color:#ffffff;
                                            border:2px dashed #3b82f6;
                                            border-radius:10px;
                                        ">

                                            <span class="otp-code" style="
                                                display:inline-block;
                                                font-size:36px;
                                                font-weight:bold;
                                                letter-spacing:9px;
                                                color:#1d4ed8;
                                            ">
                                                {otp}
                                            </span>

                                        </div>

                                        <p style="
                                            margin:18px 0 0;
                                            font-size:12px;
                                            color:#64748b;
                                        ">
                                            Enter this code in your application.
                                        </p>

                                    </div>

                                    <!-- EXPIRY NOTICE -->
                                    <table width="100%" cellpadding="0"
                                        cellspacing="0" border="0"
                                        style="
                                            background-color:#fff7ed;
                                            border-left:4px solid #f59e0b;
                                            border-radius:6px;
                                        ">
                                        <tr>
                                            <td style="padding:15px;">

                                                <p style="
                                                    margin:0;
                                                    font-size:14px;
                                                    font-weight:bold;
                                                    color:#9a3412;
                                                ">
                                                    OTP Expiration Notice
                                                </p>

                                                <p style="
                                                    margin:7px 0 0;
                                                    font-size:13px;
                                                    line-height:1.6;
                                                    color:#9a3412;
                                                ">
                                                    This OTP is valid for
                                                    <strong>10 minutes</strong>
                                                    only.
                                                </p>

                                            </td>
                                        </tr>
                                    </table>

                                    <p style="
                                        margin-top:25px;
                                        font-size:13px;
                                        line-height:1.7;
                                        color:#64748b;
                                    ">
                                        If you did not request a password reset,
                                        please ignore this email.
                                        Never share your OTP with anyone.
                                    </p>

                                </td>
                            </tr>

                            <!-- FOOTER -->
                            <tr>
                                <td align="center"
                                    style="
                                        padding:24px 20px;
                                        background-color:#f8fafc;
                                        border-top:1px solid #e2e8f0;
                                    ">

                                    <p style="
                                        margin:0;
                                        font-size:13px;
                                        font-weight:bold;
                                        color:#334155;
                                    ">
                                        Bariflo Labs Technical Team
                                    </p>

                                    <p style="
                                        margin:8px 0 0;
                                        font-size:11px;
                                        color:#94a3b8;
                                    ">
                                        © 2026 Bariflo Labs. All rights reserved.
                                    </p>

                                    <p style="
                                        margin:8px 0 0;
                                        font-size:11px;
                                        color:#94a3b8;
                                    ">
                                        This is an automated security notification.
                                    </p>

                                </td>
                            </tr>

                        </table>

                    </td>
                </tr>

            </table>

        </body>
        </html>
        """

        try:
            send_mail(
                subject=subject,
                message=plain_message,
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[user.email],
                html_message=html_message,
                fail_silently=False,
            )

        except Exception:
            user.reset_otp = None
            user.reset_otp_created_at = None

            user.save(
                update_fields=[
                    "reset_otp",
                    "reset_otp_created_at",
                    "updated_at",
                ]
            )

            return Response(
                {
                    "success": False,
                    "message": "Unable to send OTP email. Please try again.",
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        return Response(
            {
                "success": True,
                "message": "OTP has been sent to your registered email.",
            },
            status=status.HTTP_200_OK,
        )


# ==========================================================
#                    VERIFY OTP
# ==========================================================
class VerifyOTPView(APIView):

    permission_classes = [AllowAny]

    def post(self, request):

        email = request.data.get("email")
        otp = request.data.get("otp")

        # --------------------------------------------------
        # Validate input
        # --------------------------------------------------
        if not email or not otp:

            return Response(
                {
                    "success": False,
                    "message": "Email and OTP are required.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        email = str(email).strip().lower()
        otp = str(otp).strip()

        # --------------------------------------------------
        # Find user
        # --------------------------------------------------
        try:

            user = User.objects.get(email__iexact=email)

        except User.DoesNotExist:

            return Response(
                {
                    "success": False,
                    "message": "Invalid OTP verification request.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # --------------------------------------------------
        # Check OTP exists
        # --------------------------------------------------
        if not user.reset_otp:

            return Response(
                {
                    "success": False,
                    "message": "Invalid or expired OTP.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # --------------------------------------------------
        # Check OTP
        # --------------------------------------------------
        if user.reset_otp != otp:

            return Response(
                {
                    "success": False,
                    "message": "Invalid OTP.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # --------------------------------------------------
        # Check OTP creation time
        # --------------------------------------------------
        if not user.reset_otp_created_at:

            return Response(
                {
                    "success": False,
                    "message": "Invalid or expired OTP.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # --------------------------------------------------
        # Check OTP expiry
        # --------------------------------------------------
        otp_expiry = user.reset_otp_created_at + timedelta(minutes=10)

        if timezone.now() > otp_expiry:

            user.reset_otp = None
            user.reset_otp_created_at = None

            user.save(
                update_fields=[
                    "reset_otp",
                    "reset_otp_created_at",
                    "updated_at",
                ]
            )

            return Response(
                {
                    "success": False,
                    "message": "OTP has expired. Please request a new OTP.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # --------------------------------------------------
        # OTP is valid
        # --------------------------------------------------
        return Response(
            {
                "success": True,
                "message": "OTP verified successfully.",
            },
            status=status.HTTP_200_OK,
        )


# ==========================================================
#                    RESET PASSWORD
# ==========================================================
class ResetPasswordView(APIView):

    permission_classes = [AllowAny]

    def post(self, request):

        email = request.data.get("email")
        new_password = request.data.get("new_password")
        confirm_password = request.data.get("confirm_password")

        # --------------------------------------------------
        # Validate input
        # --------------------------------------------------
        if not all(
            [
                email,
                new_password,
                confirm_password,
            ]
        ):

            return Response(
                {
                    "success": False,
                    "message": (
                        "Email, new password and " "confirm password are required."
                    ),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        email = str(email).strip().lower()

        # --------------------------------------------------
        # Find user
        # --------------------------------------------------
        try:

            user = User.objects.get(email__iexact=email)

        except User.DoesNotExist:

            return Response(
                {
                    "success": False,
                    "message": "Invalid password reset request.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # --------------------------------------------------
        # Check OTP verification
        # --------------------------------------------------
        if not user.reset_otp:

            return Response(
                {
                    "success": False,
                    "message": (
                        "OTP verification is required " "before changing the password."
                    ),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # --------------------------------------------------
        # Check OTP expiry
        # --------------------------------------------------
        if not user.reset_otp_created_at:

            return Response(
                {
                    "success": False,
                    "message": "OTP verification has expired.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        otp_expiry = user.reset_otp_created_at + timedelta(minutes=10)

        if timezone.now() > otp_expiry:

            user.reset_otp = None
            user.reset_otp_created_at = None

            user.save(
                update_fields=[
                    "reset_otp",
                    "reset_otp_created_at",
                    "updated_at",
                ]
            )

            return Response(
                {
                    "success": False,
                    "message": (
                        "OTP verification has expired. " "Please request a new OTP."
                    ),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # --------------------------------------------------
        # Check password confirmation
        # --------------------------------------------------
        if new_password != confirm_password:

            return Response(
                {
                    "success": False,
                    "message": ("New password and confirm password " "do not match."),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # --------------------------------------------------
        # Password length
        # --------------------------------------------------
        if len(new_password) < 6:

            return Response(
                {
                    "success": False,
                    "message": "Password must be at least 6 characters.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # --------------------------------------------------
        # Check same password
        # --------------------------------------------------
        if user.check_password(new_password):

            return Response(
                {
                    "success": False,
                    "message": (
                        "New password must be different " "from the old password."
                    ),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # --------------------------------------------------
        # Change password
        # --------------------------------------------------
        user.set_password(new_password)

        # --------------------------------------------------
        # Clear OTP after successful password reset
        # --------------------------------------------------
        user.reset_otp = None
        user.reset_otp_created_at = None

        user.save(
            update_fields=[
                "password",
                "reset_otp",
                "reset_otp_created_at",
                "updated_at",
            ]
        )

        return Response(
            {
                "success": True,
                "message": "Password reset successfully.",
            },
            status=status.HTTP_200_OK,
        )


# ==========================================================
#                    RESEND OTP
# ==========================================================


class ResendOTPView(APIView):

    permission_classes = [AllowAny]

    def post(self, request):

        email = request.data.get("email")

        # --------------------------------------------------
        # Validate email
        # --------------------------------------------------
        if not email:
            return Response(
                {
                    "success": False,
                    "message": "Email is required.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        email = str(email).strip().lower()

        # --------------------------------------------------
        # Find user
        # --------------------------------------------------
        try:
            user = User.objects.get(email__iexact=email)

        except User.DoesNotExist:
            return Response(
                {
                    "success": True,
                    "message": (
                        "If the email is registered, " "a new OTP has been sent."
                    ),
                },
                status=status.HTTP_200_OK,
            )

        # --------------------------------------------------
        # Check active
        # --------------------------------------------------
        if not user.is_active:
            return Response(
                {
                    "success": False,
                    "message": "User account is inactive.",
                },
                status=status.HTTP_403_FORBIDDEN,
            )

        # --------------------------------------------------
        # Generate new OTP
        # --------------------------------------------------
        otp = str(random.randint(100000, 999999))

        # --------------------------------------------------
        # Update OTP
        # --------------------------------------------------
        user.reset_otp = otp
        user.reset_otp_created_at = timezone.now()

        user.save(
            update_fields=[
                "reset_otp",
                "reset_otp_created_at",
                "updated_at",
            ]
        )

        # --------------------------------------------------
        # Email Subject
        # --------------------------------------------------
        subject = "New Password Reset OTP - IOCL Water Treatment System"

        # --------------------------------------------------
        # Plain Text Message
        # --------------------------------------------------
        plain_message = (
            f"Hello,\n\n"
            f"Your new password reset verification code is: {otp}\n\n"
            f"This verification code is valid for 10 minutes.\n\n"
            f"If you did not request a password reset, "
            f"please ignore this email.\n\n"
            f"Regards,\n"
            f"Bariflo Labs Technical Team"
        )

        # --------------------------------------------------
        # HTML Email Template
        # --------------------------------------------------

        html_message = f"""
        <!DOCTYPE html>
        <html>
        <head>
            <meta charset="UTF-8">
            <meta name="viewport" content="width=device-width, initial-scale=1.0">

            <style>
                @keyframes pulse {{
                    0% {{ transform: scale(1); }}
                    50% {{ transform: scale(1.05); }}
                    100% {{ transform: scale(1); }}
                }}

                @keyframes fadeIn {{
                    from {{
                        opacity: 0;
                        transform: translateY(-15px);
                    }}
                    to {{
                        opacity: 1;
                        transform: translateY(0);
                    }}
                }}

                @keyframes glow {{
                    0% {{ box-shadow: 0 0 5px #60a5fa; }}
                    50% {{ box-shadow: 0 0 18px #60a5fa; }}
                    100% {{ box-shadow: 0 0 5px #60a5fa; }}
                }}

                .email-container {{
                    animation: fadeIn 0.8s ease-in-out;
                }}

                .otp-box {{
                    animation: pulse 2s infinite;
                }}

                .otp-code {{
                    animation: glow 2s infinite;
                }}

                @media only screen and (max-width: 600px) {{
                    .email-container {{
                        width: 100% !important;
                        padding: 20px !important;
                    }}

                    .otp-code {{
                        font-size: 29px !important;
                        letter-spacing: 6px !important;
                    }}
                }}
            </style>
        </head>

        <body style="
            margin: 0;
            padding: 0;
            background-color: #eef2f7;
            font-family: Arial, Helvetica, sans-serif;
        ">

            <table width="100%" cellpadding="0" cellspacing="0"
                border="0" style="background-color:#eef2f7; padding:35px 10px;">

                <tr>
                    <td align="center">

                        <table class="email-container"
                            width="560"
                            cellpadding="0"
                            cellspacing="0"
                            border="0"
                            style="
                                max-width:560px;
                                width:100%;
                                background:#ffffff;
                                border-radius:14px;
                                overflow:hidden;
                                box-shadow:0 8px 30px rgba(0,0,0,0.10);
                            ">

                            <!-- HEADER -->
                            <tr>
                                <td align="center"
                                    style="
                                        padding:38px 25px;
                                        background-color:#123b70;
                                        background-image:linear-gradient(135deg,#123b70,#0878c9);
                                        color:#ffffff;
                                    ">

                                    <div style="
                                        font-size:12px;
                                        letter-spacing:3px;
                                        font-weight:bold;
                                        color:#bfdbfe;
                                        margin-bottom:12px;
                                    ">
                                        BARIFLO LABS
                                    </div>

                                    <h1 style="
                                        margin:0;
                                        font-size:25px;
                                        color:#ffffff;
                                        font-weight:700;
                                    ">
                                        IOCL Water Treatment System
                                    </h1>

                                    <p style="
                                        margin:12px 0 0;
                                        font-size:14px;
                                        color:#dbeafe;
                                    ">
                                        Secure Account Verification
                                    </p>

                                </td>
                            </tr>

                            <!-- BODY -->
                            <tr>
                                <td style="padding:35px 30px 20px;">

                                    <p style="
                                        margin:0 0 15px;
                                        font-size:17px;
                                        color:#1e293b;
                                        font-weight:bold;
                                    ">
                                        Hello,
                                    </p>

                                    <p style="
                                        font-size:14px;
                                        line-height:1.8;
                                        color:#64748b;
                                    ">
                                        You requested a new password reset
                                        verification code. Use the OTP below
                                        to continue resetting your password.
                                    </p>

                                    <!-- OTP SECTION -->
                                    <div style="
                                        margin:30px 0;
                                        padding:25px 15px;
                                        text-align:center;
                                        background-color:#eff6ff;
                                        border:1px solid #bfdbfe;
                                        border-radius:12px;
                                    ">

                                        <p style="
                                            margin:0 0 18px;
                                            font-size:12px;
                                            font-weight:bold;
                                            letter-spacing:2px;
                                            color:#2563eb;
                                            text-transform:uppercase;
                                        ">
                                            Your New Verification Code
                                        </p>

                                        <div class="otp-box" style="
                                            display:inline-block;
                                            padding:17px 22px;
                                            background-color:#ffffff;
                                            border:2px dashed #3b82f6;
                                            border-radius:10px;
                                        ">

                                            <span class="otp-code" style="
                                                display:inline-block;
                                                font-size:36px;
                                                font-weight:bold;
                                                letter-spacing:9px;
                                                color:#1d4ed8;
                                            ">
                                                {otp}
                                            </span>

                                        </div>

                                        <p style="
                                            margin:18px 0 0;
                                            font-size:12px;
                                            color:#64748b;
                                        ">
                                            Enter this code in your application.
                                        </p>

                                    </div>

                                    <!-- EXPIRY NOTICE -->
                                    <table width="100%" cellpadding="0"
                                        cellspacing="0" border="0"
                                        style="
                                            background-color:#fff7ed;
                                            border-left:4px solid #f59e0b;
                                            border-radius:6px;
                                        ">
                                        <tr>
                                            <td style="padding:15px;">

                                                <p style="
                                                    margin:0;
                                                    font-size:14px;
                                                    font-weight:bold;
                                                    color:#9a3412;
                                                ">
                                                    OTP Expiration Notice
                                                </p>

                                                <p style="
                                                    margin:7px 0 0;
                                                    font-size:13px;
                                                    line-height:1.6;
                                                    color:#9a3412;
                                                ">
                                                    This OTP is valid for
                                                    <strong>10 minutes</strong>
                                                    only. Your previous OTP is
                                                    no longer valid.
                                                </p>

                                            </td>
                                        </tr>
                                    </table>

                                    <p style="
                                        margin-top:25px;
                                        font-size:13px;
                                        line-height:1.7;
                                        color:#64748b;
                                    ">
                                        If you did not request this password
                                        reset, please ignore this email.
                                        Never share your OTP with anyone.
                                    </p>

                                </td>
                            </tr>

                            <!-- FOOTER -->
                            <tr>
                                <td align="center"
                                    style="
                                        padding:24px 20px;
                                        background-color:#f8fafc;
                                        border-top:1px solid #e2e8f0;
                                    ">

                                    <p style="
                                        margin:0;
                                        font-size:13px;
                                        font-weight:bold;
                                        color:#334155;
                                    ">
                                        Bariflo Labs Technical Team
                                    </p>

                                    <p style="
                                        margin:8px 0 0;
                                        font-size:11px;
                                        color:#94a3b8;
                                    ">
                                        © 2026 Bariflo Labs. All rights reserved.
                                    </p>

                                    <p style="
                                        margin:8px 0 0;
                                        font-size:11px;
                                        color:#94a3b8;
                                    ">
                                        This is an automated security notification.
                                    </p>

                                </td>
                            </tr>

                        </table>

                    </td>
                </tr>

            </table>

        </body>
        </html>
        """

        # --------------------------------------------------
        # Send Email
        # --------------------------------------------------
        try:
            send_mail(
                subject=subject,
                message=plain_message,
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[user.email],
                html_message=html_message,
                fail_silently=False,
            )

        except Exception:
            user.reset_otp = None
            user.reset_otp_created_at = None

            user.save(
                update_fields=[
                    "reset_otp",
                    "reset_otp_created_at",
                    "updated_at",
                ]
            )

            return Response(
                {
                    "success": False,
                    "message": "Unable to send OTP email. Please try again.",
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        return Response(
            {
                "success": True,
                "message": ("A new OTP has been sent to your registered email."),
            },
            status=status.HTTP_200_OK,
        )


# ==========================================================
#                      CHANGE PASSWORD
# ==========================================================
class ChangePasswordView(APIView):

    authentication_classes = [CustomJWTAuthentication]

    permission_classes = [IsAuthenticated]

    def post(self, request):

        user = request.user

        old_password = request.data.get("old_password")

        new_password = request.data.get("new_password")

        confirm_password = request.data.get("confirm_password")

        # --------------------------------------------------
        # Validate input
        # --------------------------------------------------
        if not old_password or not new_password or not confirm_password:

            return Response(
                {
                    "success": False,
                    "message": (
                        "Old password, new password and "
                        "confirm password are required."
                    ),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # --------------------------------------------------
        # Check old password
        # --------------------------------------------------
        if not user.check_password(old_password):

            return Response(
                {
                    "success": False,
                    "message": "Old password is incorrect.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # --------------------------------------------------
        # Check new password
        # --------------------------------------------------
        if new_password != confirm_password:

            return Response(
                {
                    "success": False,
                    "message": ("New password and confirm password " "do not match."),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # --------------------------------------------------
        # Check password length
        # --------------------------------------------------
        if len(new_password) < 6:

            return Response(
                {
                    "success": False,
                    "message": ("Password must be at least " "6 characters."),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # --------------------------------------------------
        # Check same password
        # --------------------------------------------------
        if user.check_password(new_password):

            return Response(
                {
                    "success": False,
                    "message": ("New password must be different " "from old password."),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # --------------------------------------------------
        # Update password
        # --------------------------------------------------
        user.set_password(new_password)

        user.save(
            update_fields=[
                "password",
                "updated_at",
            ]
        )

        return Response(
            {
                "success": True,
                "message": ("Password changed successfully."),
            },
            status=status.HTTP_200_OK,
        )


# ==========================================================
#                      USER PROFILE
# ==========================================================
class UserProfileView(APIView):

    authentication_classes = [CustomJWTAuthentication]

    permission_classes = [IsAuthenticated]

    # ------------------------------------------------------
    # GET PROFILE
    # ------------------------------------------------------
    def get(self, request):

        user = request.user

        return Response(
            {
                "success": True,
                "data": UserSerializer(user).data,
            },
            status=status.HTTP_200_OK,
        )

    # ------------------------------------------------------
    # UPDATE PROFILE
    # ------------------------------------------------------
    def put(self, request):

        user = request.user

        serializer = UserSerializer(
            user,
            data=request.data,
            partial=True,
        )

        serializer.is_valid(raise_exception=True)

        serializer.save()

        return Response(
            {
                "success": True,
                "message": ("Profile updated successfully."),
                "data": serializer.data,
            },
            status=status.HTTP_200_OK,
        )
