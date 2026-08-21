import React from 'react'
import ReactDOM from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import { ConfigProvider, theme } from 'antd'
import App from './App'
import './style.css'

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <ConfigProvider
      theme={{
        algorithm: theme.darkAlgorithm,
        token: {
          colorPrimary: '#5c789d',
          colorInfo: '#6d89ad',
          colorSuccess: '#5f9b79',
          colorWarning: '#b7945d',
          colorError: '#b76565',
          colorBgBase: '#0c1118',
          colorBgContainer: '#141c27',
          colorBgElevated: '#1b2533',
          colorBorder: '#293748',
          colorText: '#e4eaf2',
          colorTextSecondary: '#8d9bad',
          borderRadius: 7,
          fontSize: 14,
        },
      }}
    >
      <BrowserRouter>
        <App />
      </BrowserRouter>
    </ConfigProvider>
  </React.StrictMode>,
)
