import React from 'react'
import { Routes, Route, Navigate } from "react-router-dom"
import Login from './pages/Login'
import Layout from './pages/Layout'
import Booking from './pages/Bookings'
import RoomConfig from './pages/Config'
import Calender from './pages/Calender'
import Settings from './pages/Settings'
import Customers from './pages/Customers'
function App() {
  return (
    <>
      <Routes>
        <Route path='/' element={<Login />} />
        <Route path='/login' element={<Login />} />
        <Route path="/dashboard" element={<Layout />}>
          <Route index element={<Navigate to="bookings" replace />} />
          <Route path="bookings" element={<Booking />} />
          <Route path="properties" element={<RoomConfig />} />
          <Route path="analytics" element={<Calender />} />
          <Route path="reviews" element={<Customers />} />
          <Route path="messages" element={"<MessagesPage />"} />
          <Route path="payments" element={"<PaymentsPage />"} />
          <Route path="settings" element={<Settings />} />
          <Route path="help" element={"<HelpPage />"} />
        </Route>
      </Routes>
    </>
  )
}

export default App
