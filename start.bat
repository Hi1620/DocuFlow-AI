@echo off
echo The unauthenticated Streamlit fallback is disabled by default.
echo Use start_api.bat and start_react.bat for the authenticated application.
echo.
echo For trusted local development only, explicitly enable the Streamlit fallback:
echo   set DOCUFLOW_ENV=development
echo   set DOCUFLOW_ALLOW_UNAUTHENTICATED_STREAMLIT=1
echo   set STREAMLIT_SERVER_ADDRESS=127.0.0.1
echo   .venv\Scripts\python.exe -m streamlit run app.py --server.address 127.0.0.1
exit /b 1
